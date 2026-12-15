"""What the command reports and how it ends."""


class CliError(Exception):
    """Something to tell whoever ran the command, which also says what to do about it. It goes to
    standard error and the command ends with exit code 1.
    """

    exit_code = 1

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message
