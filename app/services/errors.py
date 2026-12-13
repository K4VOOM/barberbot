class SlotTakenError(Exception):
    """The selected slot is no longer available."""


class NotFoundError(Exception):
    """A requested catalog record was not found."""

