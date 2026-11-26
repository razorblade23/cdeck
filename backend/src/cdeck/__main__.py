import uvicorn

from cdeck.config import get_settings

# How long a shutdown waits for connections to close. An open Terminal or event stream closes at
# once, unless its browser has stopped reading, which would otherwise hold the shutdown up for as
# long as it lasts.
SHUTDOWN_TIMEOUT_SECONDS = 5


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "cdeck.main:app",
        host=settings.host,
        port=settings.port,
        timeout_graceful_shutdown=SHUTDOWN_TIMEOUT_SECONDS,
    )


if __name__ == "__main__":
    main()
