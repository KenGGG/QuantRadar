"""P-B smoke test: combine(a, b) merges two code->weight dicts.

Pure Python 3 standard library. Two assert-based tests live in this file.
"""

def combine(a, b):
    result = dict(a)
    for code, weight in b.items():
        result[code] = result.get(code, 0) + weight
    return result


def test_adds_weights_for_same_code():
    a = {"600000": 1.0, "000001": 2.0}
    b = {"600000": 3.0, "300750": 4.0}
    expected = {"600000": 4.0, "000001": 2.0, "300750": 4.0}
    assert combine(a, b) == expected


def test_does_not_modify_inputs():
    a = {"600000": 1.0, "000001": 2.0}
    b = {"600000": 3.0, "300750": 4.0}
    a_copy = dict(a)
    b_copy = dict(b)
    combine(a, b)
    assert a == a_copy
    assert b == b_copy


if __name__ == "__main__":
    test_adds_weights_for_same_code()
    test_does_not_modify_inputs()
    print("qr_pilot_b: all tests passed")
