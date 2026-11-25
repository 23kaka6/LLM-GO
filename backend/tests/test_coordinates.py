import pytest

from go_engine.coordinates import classify_token, gtp_to_point, point_to_gtp


def test_gtp_origin_and_skip_i():
    assert gtp_to_point("A1", 19) == (18, 0)
    assert gtp_to_point("D4", 19) == (15, 3)
    assert gtp_to_point("T19", 19) == (0, 18)
    assert point_to_gtp(15, 3, 19) == "D4"
    assert classify_token("I10", 19)[0] == "out_of_bounds"
    assert classify_token("Z9", 19)[0] == "out_of_bounds"
    assert classify_token("K10", 9)[0] == "out_of_bounds"
    assert classify_token("pass", 19) == ("pass", None)
    assert classify_token("RESIGN", 19) == ("resign", None)
    assert classify_token("resign", 19) == ("resign", None)
    assert classify_token("你好", 19)[0] == "format"


def test_gtp_to_point_rejects_non_point_tokens():
    with pytest.raises(ValueError):
        gtp_to_point("I10", 19)
    with pytest.raises(ValueError):
        gtp_to_point("PASS", 19)


def test_point_to_gtp_rejects_out_of_bounds():
    with pytest.raises(ValueError):
        point_to_gtp(-1, 0, 19)
    with pytest.raises(ValueError):
        point_to_gtp(0, 19, 19)