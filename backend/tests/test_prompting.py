from go_engine.prompting import append_correction, initial_messages, parse_reply


def test_parse_move_markers_and_reject_bare_coord():
    assert parse_reply("分析\n**MOVE: q16**", 19).coord == "Q16"
    assert parse_reply("`MOVE: pass`", 19).coord == "PASS"
    bare = parse_reply("Q16", 19)
    assert bare.error_type == "format_error"
    assert parse_reply("MOVE: I10", 19).error_type == "out_of_bounds"
    think = parse_reply("<think>MOVE: A1</think>\n最后\nMOVE: D4", 19)
    assert think.coord == "D4"
    assert parse_reply("<think>MOVE: A1</think>", 19).error_type == "format_error"


def test_bare_i_is_format_error_and_last_marker_wins():
    assert parse_reply("MOVE: I", 19).error_type == "format_error"
    assert parse_reply("MOVE: I10", 19).error_type == "out_of_bounds"
    assert parse_reply("MOVE: Z9", 19).error_type == "out_of_bounds"
    replaced = parse_reply("MOVE: D4\nMOVE: 你好", 19)
    assert replaced.error_type == "format_error"
    assert replaced.coord is None
    assert parse_reply("MOVE: 你好", 19).error_type == "format_error"


def test_prompt_modes_and_correction_text():
    ascii_msgs = initial_messages(size=9, komi=5.5, to_play="B", mode="ascii_and_history",
                                  ascii_board="  A B\n9 . .\n", history=[("B", "D4")])
    history_msgs = initial_messages(size=9, komi=5.5, to_play="W", mode="history_only",
                                    ascii_board="SHOULD NOT APPEAR", history=[("B", "D4")])
    assert "SHOULD NOT APPEAR" not in history_msgs[-1]["content"]
    assert "1. B D4" in ascii_msgs[-1]["content"]
    assert "MOVE:" in ascii_msgs[0]["content"]
    original_len = len(ascii_msgs)
    retried = append_correction(ascii_msgs, "MOVE: D4", "该交叉点已有棋子", truncated=True)
    assert len(ascii_msgs) == original_len
    assert retried[-2]["content"] == "MOVE: D4"
    assert "max_tokens" in retried[-1]["content"]
