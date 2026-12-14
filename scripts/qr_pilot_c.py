"""P-C independent smoke test: research-code validation.

Pure Python 3 standard library. The implementation and its two assert-based
tests live in the same file so it can be run standalone:

    python -B scripts/qr_pilot_c.py
"""

import re


def valid(code):
    """Return True only for a research number.

    Accepted forms:
      - "Q" followed by exactly three ASCII digits (e.g. Q123)
      - "R" followed by exactly four ASCII digits (e.g. R1234)
    """
    if not isinstance(code, str):
        return False
    return (
        re.fullmatch(r"Q[0-9]{3}", code) is not None
        or re.fullmatch(r"R[0-9]{4}", code) is not None
    )


def test_valid_accepts_expected_formats():
    assert valid("Q123") is True
    assert valid("R1234") is True
    assert valid("Q000") is True
    assert valid("R0000") is True


def test_valid_rejects_bad_formats():
    for bad in (
        "",
        "Q12",
        "Q1234",
        "R123",
        "R12345",
        "S123",
        "Q12a",
        "Q 123",
        "Q123\n",
        None,
    ):
        assert valid(bad) is False, bad


if __name__ == "__main__":
    test_valid_accepts_expected_formats()
    test_valid_rejects_bad_formats()
    print("qr_pilot_c: all tests passed")
