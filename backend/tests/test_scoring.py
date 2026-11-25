from go_engine.board import BLACK, WHITE, Board, load_stones
from go_engine.coordinates import gtp_to_point


def test_empty_board_is_all_dame_and_komi_goes_to_white():
    score = Board(9).score(set(), 5.5)
    assert score.black == 0
    assert score.white == 5.5
    assert score.winner == "W"


def test_dead_stone_becomes_opponent_territory():
    stones = {c: BLACK for c in ["B2", "C2", "D2", "B3", "D3", "B4", "C4", "D4"]}
    stones["C3"] = WHITE
    b = load_stones(9, stones)
    score = b.score({gtp_to_point("C3", 9)}, 5.5)
    assert score.points["C3"] == "territory_b"
    assert score.points["A1"] == "territory_b"
    assert score.black == 81
    assert score.white == 5.5


def test_edge_territory_splits_on_a_dame_column():
    stones = {}
    for rank in range(1, 10):
        stones[f"C{rank}"] = BLACK
        stones[f"E{rank}"] = WHITE
    score = load_stones(9, stones).score(set(), 5.5)
    assert score.points["A1"] == "territory_b"
    assert score.points["B9"] == "territory_b"
    assert score.points["D1"] == "dame"
    assert score.points["F1"] == "territory_w"
    assert score.black == 27
    assert score.white == 50.5


def test_dame_between_both_colors_scores_nothing():
    b = load_stones(9, {"A1": BLACK, "C1": WHITE})
    score = b.score(set(), 7.5)
    assert score.points["B1"] == "dame"
    assert score.black == 1
    assert score.white == 8.5


def test_ascii_labels_skip_i_and_put_rank_1_at_the_bottom():
    text = load_stones(19, {"D4": BLACK, "Q16": WHITE}).to_ascii(gtp_to_point("D4", 19))
    lines = text.splitlines()
    assert "I" not in lines[0].split()
    assert lines[-1].startswith(" 1 ")
    assert lines[0].split()[3] == "D"
