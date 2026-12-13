"""Exceptions raised by the Phase D evaluation harness."""


class DatasetError(Exception):
    """Raised when the dataset is missing, malformed or fails validation."""


class SplitError(Exception):
    """Raised when the chronological split is invalid."""


class BaselineError(Exception):
    """Raised when a baseline forecaster cannot be built or run."""


class PreregistrationError(Exception):
    """Raised when the pre-registration is missing, invalid or altered."""


class SealedAccessError(Exception):
    """Raised on access to sealed Test_Period data without the test token."""
