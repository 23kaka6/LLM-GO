from go_engine.sgf import moves_to_sgf


def test_sgf_header_pass_and_gtp_d4():
    text = moves_to_sgf(
        size=19,
        komi=7.5,
        black_name="Human",
        white_name="Demo",
        result="B+F",
        date="2026-11-25",
        moves=[("B", "D4"), ("W", "PASS")],
    )
    assert text.startswith("(;GM[1]FF[4]CA[UTF-8]SZ[19]KM[7.5]RU[Chinese]")
    assert "PB[Human]PW[Demo]RE[B+F]DT[2026-11-25]" in text
    assert ";B[dp]" in text
    assert ";W[]" in text