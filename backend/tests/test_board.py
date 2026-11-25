import pytest

from go_engine.board import BLACK, EMPTY, WHITE, IllegalMove, load_stones
from go_engine.coordinates import gtp_to_point


def test_occupied_does_not_mutate():
    b = load_stones(9, {"D4": WHITE})
    before = [row[:] for row in b.grid]
    seen = set(b.seen)
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("D4", 9))
    assert exc.value.error_type == "occupied"
    assert exc.value.detail == "该交叉点已有棋子"
    assert b.grid == before and b.seen == seen


def test_single_capture():
    b = load_stones(9, {"C4": BLACK, "E4": BLACK, "D5": BLACK, "D4": WHITE})
    captured = b.play(BLACK, *gtp_to_point("D3", 9))
    assert captured == [gtp_to_point("D4", 9)]
    assert b.grid[gtp_to_point("D4", 9)[0]][gtp_to_point("D4", 9)[1]] == EMPTY


def test_suicide_does_not_mutate():
    b = load_stones(9, {"C4": WHITE, "E4": WHITE, "D5": WHITE, "D3": WHITE})
    before = [row[:] for row in b.grid]
    seen = set(b.seen)
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("D4", 9))
    assert exc.value.error_type == "suicide"
    assert exc.value.detail == "禁入点（自杀）"
    assert b.grid == before and b.seen == seen


def test_snapback_captures_before_suicide_check():
    b = load_stones(9, {"A3": BLACK, "B2": BLACK, "B1": BLACK, "A2": WHITE})
    captured = b.play(BLACK, *gtp_to_point("A1", 9))
    assert captured == [gtp_to_point("A2", 9)]
    assert b.grid[gtp_to_point("A1", 9)[0]][gtp_to_point("A1", 9)[1]] == BLACK


def test_simple_ko_then_recapture_after_tenuki():
    # 黑 C4 只剩 D4 一口气。白下 D4 提子后，白子只剩 C4 一口气。
    b = load_stones(9, {
        "C5": WHITE, "C3": WHITE, "B4": WHITE, "C4": BLACK,
        "D5": BLACK, "D3": BLACK, "E4": BLACK,
    })
    b.play(WHITE, *gtp_to_point("D4", 9))
    ko_grid = [row[:] for row in b.grid]
    ko_seen = set(b.seen)
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("C4", 9))
    assert exc.value.error_type == "ko_violation"
    assert exc.value.detail == "全局同形禁着（打劫）"
    assert b.grid == ko_grid and b.seen == ko_seen
    b.play(BLACK, *gtp_to_point("A1", 9))
    b.play(WHITE, *gtp_to_point("A2", 9))
    b.play(BLACK, *gtp_to_point("C4", 9))
