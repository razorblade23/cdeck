import sys

# How long a shutdown waits for connections to close. An open Terminal or event stream closes at
# once, unless its browser has stopped reading, which would otherwise hold the shutdown up for as
# long as it lasts.
SHUTDOWN_TIMEOUT_SECONDS = 5


def main() -> None:
    if len(sys.argv) > 1:  # `cdeck task ...`, which must not wait for the server to be imported
        from cdeck.cli import main as run_command

        sys.exit(run_command())
    import uvicorn

    from cdeck.config import get_settings

    settings = get_settings()
    uvicorn.run(
        "cdeck.main:app",
        host=settings.host,
        port=settings.port,
        timeout_graceful_shutdown=SHUTDOWN_TIMEOUT_SECONDS,
    )


if __name__ == "__main__":
    main()
