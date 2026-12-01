import re

COLUMNS = "ABCDEFGHJKLMNOPQRST"

_COORD_RE = re.compile(r"^([A-Za-z])(\d+)$")


def classify_token(token: str, size: int) -> tuple[str, tuple[int, int] | None]:
    if token == "":
        return ("format", None)

    upper = token.upper()
    if upper == "PASS":
        return ("pass", None)
    if upper == "RESIGN":
        return ("resign", None)

    match = _COORD_RE.match(token)
    if not match:
        return ("format", None)

    letter = match.group(1).upper()
    row_num = int(match.group(2))

    if letter not in COLUMNS:
        return ("out_of_bounds", None)

    col = COLUMNS.index(letter)
    if col >= size or row_num < 1 or row_num > size:
        return ("out_of_bounds", None)

    row = size - row_num
    return ("point", (row, col))


def gtp_to_point(coord: str, size: int) -> tuple[int, int]:
    category, point = classify_token(coord, size)
    if category != "point":
        raise ValueError(coord)
    return point


def point_to_gtp(row: int, col: int, size: int) -> str:
    if not (0 <= row < size and 0 <= col < size):
        raise ValueError((row, col))
    return f"{COLUMNS[col]}{size - row}"