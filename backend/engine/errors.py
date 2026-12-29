class ProcessingError(Exception):
    """Application exception."""


class ImageReadError(ProcessingError):
    """Application exception."""


class ParameterError(ProcessingError):
    """Application exception."""
