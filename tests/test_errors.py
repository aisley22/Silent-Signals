"""Tests for app/errors.py."""

import pytest

from app.errors import (
    AllSourcesUnavailableError,
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
    MalformedResponseError,
    SilentSignalsError,
)


@pytest.mark.parametrize(
    "error_class",
    [
        InvalidCoordinatesError,
        DataFetchError,
        FetchTimeoutError,
        FetchHTTPError,
        MalformedResponseError,
        AllSourcesUnavailableError,
    ],
)
def test_every_error_derives_from_base(error_class):
    assert issubclass(error_class, SilentSignalsError)


def test_invalid_coordinates_is_also_value_error():
    assert issubclass(InvalidCoordinatesError, ValueError)
    assert not issubclass(InvalidCoordinatesError, DataFetchError)


@pytest.mark.parametrize(
    "error_class",
    [
        FetchTimeoutError,
        FetchHTTPError,
        MalformedResponseError,
        AllSourcesUnavailableError,
    ],
)
def test_fetch_errors_derive_from_data_fetch_error(error_class):
    assert issubclass(error_class, DataFetchError)


def test_base_is_an_exception():
    assert issubclass(SilentSignalsError, Exception)


def test_http_error_keeps_status_code():
    error = FetchHTTPError("boom", status_code=503)
    assert error.status_code == 503
    assert str(error) == "boom"


def test_http_error_status_code_defaults_to_none():
    assert FetchHTTPError("boom").status_code is None


def test_all_sources_errors_given():
    first, second = DataFetchError("a"), FetchTimeoutError("b")
    error = AllSourcesUnavailableError("both failed", errors=[first, second])
    assert error.errors == [first, second]
    assert str(error) == "both failed"


def test_all_sources_errors_default_to_empty_list():
    assert AllSourcesUnavailableError("none").errors == []


def test_all_sources_default_lists_not_shared():
    a = AllSourcesUnavailableError("x")
    b = AllSourcesUnavailableError("y")
    a.errors.append(DataFetchError("z"))
    assert b.errors == []


def test_configuration_error_hierarchy():
    from app.errors import ConfigurationError

    assert issubclass(ConfigurationError, SilentSignalsError)
    assert issubclass(ConfigurationError, ValueError)
    assert not issubclass(ConfigurationError, DataFetchError)


def test_http_error_reason_defaults_to_none():
    assert FetchHTTPError("boom").reason is None


def test_http_error_reason_by_keyword():
    error = FetchHTTPError("boom", status_code=404, reason="Not Found")
    assert error.reason == "Not Found"
    assert error.status_code == 404
    assert str(error) == "boom"


def test_http_error_positional_status_code():
    error = FetchHTTPError("m", 500)
    assert error.status_code == 500
    assert error.reason is None
    assert str(error) == "m"
