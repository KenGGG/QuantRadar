"""P-A independent smoke test for the manifest-action ``classify`` helper.

Pure Python 3 standard library. Increase -> "buy", decrease -> "sell",
equal -> "hold".
"""


def classify(current, target):
    """Return the manifest action implied by current vs target quantities."""
    if target > current:
        return "buy"
    if target < current:
        return "sell"
    return "hold"


def test_increase_and_equal():
    assert classify(1, 3) == "buy", "target above current must be buy"
    assert classify(2, 2) == "hold", "equal must be hold"


def test_decrease():
    assert classify(3, 1) == "sell", "target below current must be sell"


if __name__ == "__main__":
    test_increase_and_equal()
    test_decrease()
    print("ALL TESTS PASSED")
