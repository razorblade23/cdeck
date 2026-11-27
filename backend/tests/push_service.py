"""A stand-in for a push service and for the browsers behind it, on a local port.

It decrypts as a browser does (RFC 8291) with code of its own, not the library cdeck sends with,
and checks the VAPID signature as a push service does (RFC 8292).
"""

import base64
import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from cdeck.push_sender import PushTarget

CURVE = ec.SECP256R1()


def b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


class Browser:
    """The keys of a subscribed browser, which alone can read what is sent to it."""

    def __init__(self) -> None:
        self._key = ec.generate_private_key(CURVE)
        self._auth = os.urandom(16)

    def target(self, endpoint: str) -> PushTarget:
        return PushTarget(
            endpoint, b64encode(_point(self._key.public_key())), b64encode(self._auth)
        )

    def decrypt(self, body: bytes) -> bytes:
        """The one record of an `aes128gcm` body (RFC 8188)."""
        salt, record_size, id_length = body[:16], int.from_bytes(body[16:20]), body[20]
        sender_point, record = body[21 : 21 + id_length], body[21 + id_length :]
        assert len(record) <= record_size
        sender = ec.EllipticCurvePublicKey.from_encoded_point(CURVE, sender_point)
        shared = self._key.exchange(ec.ECDH(), sender)
        info = b"WebPush: info\0" + _point(self._key.public_key()) + sender_point
        material = _derive(shared, self._auth, info, 32)
        key = _derive(material, salt, b"Content-Encoding: aes128gcm\0", 16)
        nonce = _derive(material, salt, b"Content-Encoding: nonce\0", 12)
        plain = AESGCM(key).decrypt(nonce, record, None).rstrip(b"\0")
        assert plain.endswith(b"\x02"), "not marked as the last record"
        return plain[:-1]


@dataclass(frozen=True)
class Received:
    path: str
    headers: dict[str, str]  # names in lower case
    body: bytes

    def claims(self, public_key: str) -> dict:
        """The claims of the VAPID token, having checked that it is signed with this key."""
        scheme, _, parameters = self.headers["authorization"].partition(" ")
        assert scheme == "vapid"
        values = dict(part.strip().split("=", 1) for part in parameters.split(","))
        assert values["k"] == public_key
        header, claims, signature = values["t"].split(".")
        assert json.loads(b64decode(header))["alg"] == "ES256"
        raw = b64decode(signature)
        assert len(raw) == 64
        key = ec.EllipticCurvePublicKey.from_encoded_point(CURVE, b64decode(public_key))
        key.verify(  # raises InvalidSignature
            utils.encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
            f"{header}.{claims}".encode(),
            ec.ECDSA(hashes.SHA256()),
        )
        return json.loads(b64decode(claims))


class PushService:
    def __init__(self) -> None:
        self.received: list[Received] = []
        self.status = 201
        self.answer_headers: dict[str, str] = {}
        self.malformed_header = False  # set to send a header that is none
        self.delay_seconds = 0.0
        self.origin = ""

    def endpoint(self, path: str = "/send/abc") -> str:
        return self.origin + path


@contextmanager
def push_service() -> Iterator[PushService]:
    service = PushService()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["content-length"]))
            headers = {name.lower(): value for name, value in self.headers.items()}
            service.received.append(Received(self.path, headers, body))
            time.sleep(service.delay_seconds)
            self.send_response(service.status)
            for name, value in service.answer_headers.items():
                self.send_header(name, value)
            self.send_header("content-length", "0")
            if service.malformed_header:
                self.flush_headers()
                self.wfile.write(b"not a header\r\n")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.handle_error = lambda request, client_address: None  # a sender that gave up
    service.origin = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield service
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
