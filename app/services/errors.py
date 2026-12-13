class SlotTakenError(Exception):
    """The selected slot is no longer available."""


class NotFoundError(Exception):
    """A requested catalog record was not found."""


class InvalidTransition(Exception):
    """A booking status transition is not allowed."""


class ValidationFailed(Exception):
    def __init__(self, field: str, message: str = "Invalid value") -> None:
        self.field = field
        super().__init__(message)