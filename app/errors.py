"""Exception classes used across Silent Signals.

All project errors inherit from SilentSignalsError, so callers can catch
the whole family with one ``except`` clause.
"""


class SilentSignalsError(Exception):
    """Base class for every error raised by this project."""


class InvalidCoordinatesError(SilentSignalsError, ValueError):
    """Latitude or longitude is missing, not a number, or out of range."""


class ConfigurationError(SilentSignalsError, ValueError):
    """A setting (such as an environment variable) has an invalid value."""


class DataFetchError(SilentSignalsError):
    """Getting data from an external API failed."""


class FetchTimeoutError(DataFetchError):
    """The API request timed out."""


class FetchHTTPError(DataFetchError):
    """The API answered with an HTTP error status.

    ``status_code`` is the HTTP status (or None) and ``reason`` is an
    optional short explanation (or None).
    """

    def __init__(self, message, status_code=None, reason=None):
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason


class MalformedResponseError(DataFetchError):
    """The API response was not valid JSON or had an unexpected shape."""


class AllSourcesUnavailableError(DataFetchError):
    """Every data source failed, so there is nothing to report."""

    def __init__(self, message, errors=None):
        super().__init__(message)
        self.errors = list(errors) if errors is not None else []
