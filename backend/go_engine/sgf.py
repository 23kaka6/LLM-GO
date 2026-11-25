from go_engine.coordinates import COLUMNS, gtp_to_point


def _gtp_to_sgf_coord(coord: str, size: int) -> str:
    row, col = gtp_to_point(coord, size)
    return f"{COLUMNS[col].lower()}{chr(ord('a') + row)}"


def moves_to_sgf(
    *,
    size: int,
    komi: float,
    black_name: str,
    white_name: str,
    result: str,
    date: str,
    moves: list[tuple[str, str]],
) -> str:
    header = (
        f"(;GM[1]FF[4]CA[UTF-8]SZ[{size}]KM[{komi}]RU[Chinese]"
        f"PB[{black_name}]PW[{white_name}]RE[{result}]DT[{date}]"
    )
    parts = [header]
    for color, coord in moves:
        upper = coord.upper()
        if upper == "RESIGN":
            continue
        if upper == "PASS":
            parts.append(f";{color}[]")
        else:
            parts.append(f";{color}[{_gtp_to_sgf_coord(coord, size)}]")
    return "".join(parts) + ")"