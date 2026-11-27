"""Removing the images of ended Sessions. A Session can end by itself, so the host has to be told
to look again and again.
"""

import logging
from threading import Event

from cdeck.session_host import SessionHost, SessionHostError

logger = logging.getLogger(__name__)


def run_cleanup(host: SessionHost, interval_seconds: float, stop: Event) -> None:
    """Have the host remove the images of ended Sessions now and again `interval_seconds` after
    each time, until `stop` is set.
    """
    while True:
        try:
            host.remove_ended_images()
        except SessionHostError:
            pass  # tried again next time
        except Exception:  # the cleanup must go on
            logger.exception("Could not remove the images of ended Sessions")
        if stop.wait(interval_seconds):
            break
