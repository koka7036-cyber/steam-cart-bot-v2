from email.utils import formatdate

import pytest

from supplier_retry_after import MAX_RETRY_AFTER_SECONDS, retry_after_seconds


@pytest.mark.parametrize("value, expected", [
    ("30", 30), (0, 0), (" 00012 ", 12), ("999999999999", MAX_RETRY_AFTER_SECONDS),
    (True, 60), (-1, 60), ("-1", 60), ("1.5", 60), ("１２", 60),
    ("9" * 129, 60), (None, 60), ("not a date", 60),
    (formatdate(130, usegmt=True), 30), (formatdate(90, usegmt=True), 0),
    ("Sun, 99 Nov 1994 08:49:37 GMT", 60),
])
def test_retry_after_seconds(value, expected):
    assert retry_after_seconds({"rEtRy-AfTeR": value}, now=100) == expected


def test_http_date_rounds_up_and_accepts_obsolete_http_formats():
    assert retry_after_seconds({"Retry-After": formatdate(130, usegmt=True)}, now=100.25) == 30
    for value in ("Sunday, 06-Nov-94 08:49:37 GMT", "Sun Nov  6 08:49:37 1994"):
        assert retry_after_seconds({"Retry-After": value}, now=0) == 784111777
    assert retry_after_seconds(None) == 60
