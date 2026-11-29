class NotFoundError(KeyError):
    """A requested domain record or evidence file is unavailable."""


class DomainValidationError(ValueError):
    """Client request conflicts with a domain rule."""
