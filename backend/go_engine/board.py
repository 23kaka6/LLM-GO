from dataclasses import dataclass

from go_engine.coordinates import COLUMNS, gtp_to_point, point_to_gtp

EMPTY, BLACK, WHITE = 0, 1, 2

_DETAILS = {
    "occupied": "该交叉点已有棋子",
    "suicide": "禁入点（自杀）",
    "ko_violation": "全局同形禁着（打劫）",
}

_DELTAS = ((-1, 0), (1, 0), (0, -1), (0, 1))


@dataclass(frozen=True)
class ScoreResult:
    black: float
    white: float
    winner: str
    points: dict[str, str]


class IllegalMove(Exception):
    def __init__(self, error_type: str, detail: str) -> None:
        super().__init__(detail)
        self.error_type = error_type
        self.detail = detail


class Board:
    def __init__(self, size: int) -> None:
        self.size = size
        self.grid = [[EMPTY] * size for _ in range(size)]
        self.seen: set[str] = set()
        self.seen.add(self.position_hash())

    def position_hash(self) -> str:
        return "".join(str(cell) for row in self.grid for cell in row)

    def clone(self) -> "Board":
        copied = Board(self.size)
        copied.grid = [row[:] for row in self.grid]
        copied.seen = set(self.seen)
        return copied

    def play(self, color: int, row: int, col: int) -> list[tuple[int, int]]:
        if self.grid[row][col] != EMPTY:
            raise IllegalMove("occupied", _DETAILS["occupied"])

        trial = self.clone()
        trial.grid[row][col] = color
        captured = _capture_dead(trial.grid, _opponent(color))
        _, liberties = _group(trial.grid, row, col)
        if not liberties:
            raise IllegalMove("suicide", _DETAILS["suicide"])

        digest = trial.position_hash()
        if digest in self.seen:
            raise IllegalMove("ko_violation", _DETAILS["ko_violation"])

        self.grid = [line[:] for line in trial.grid]
        self.seen.add(digest)
        return captured

    def score(self, dead: set[tuple[int, int]], komi: float) -> ScoreResult:
        grid = [row[:] for row in self.grid]
        for row, col in dead:
            grid[row][col] = EMPTY

        labels = _classify_points(grid)
        points: dict[str, str] = {}
        black = 0.0
        white = 0.0
        for row in range(self.size):
            for col in range(self.size):
                kind = labels[(row, col)]
                points[point_to_gtp(row, col, self.size)] = kind
                if kind in ("live_b", "territory_b"):
                    black += 1
                elif kind in ("live_w", "territory_w"):
                    white += 1
        white += komi
        if black > white:
            winner = "B"
        elif white > black:
            winner = "W"
        else:
            winner = "draw"
        return ScoreResult(black=black, white=white, winner=winner, points=points)

    def to_ascii(self, last_move: tuple[int, int] | None = None) -> str:
        glyphs = {EMPTY: ".", BLACK: "X", WHITE: "O"}
        lines = ["   " + " ".join(COLUMNS[: self.size])]
        for row in range(self.size):
            cells = []
            for col in range(self.size):
                glyph = glyphs[self.grid[row][col]]
                if last_move == (row, col):
                    glyph = f"({glyph})"
                cells.append(glyph)
            lines.append(f"{self.size - row:>2} " + " ".join(cells))
        return "\n".join(lines)


def load_stones(size: int, stones: dict[str, int]) -> Board:
    board = Board(size)
    for coord, color in stones.items():
        row, col = gtp_to_point(coord, size)
        board.grid[row][col] = color
    board.seen.add(board.position_hash())
    return board


def _opponent(color: int) -> int:
    return WHITE if color == BLACK else BLACK


def _neighbors(size: int, row: int, col: int):
    for dr, dc in _DELTAS:
        nr, nc = row + dr, col + dc
        if 0 <= nr < size and 0 <= nc < size:
            yield nr, nc


def _group(grid: list[list[int]], row: int, col: int) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    color = grid[row][col]
    size = len(grid)
    stones: list[tuple[int, int]] = []
    liberties: set[tuple[int, int]] = set()
    stack = [(row, col)]
    visited: set[tuple[int, int]] = set()
    while stack:
        r, c = stack.pop()
        if (r, c) in visited:
            continue
        visited.add((r, c))
        stones.append((r, c))
        for nr, nc in _neighbors(size, r, c):
            occupant = grid[nr][nc]
            if occupant == EMPTY:
                liberties.add((nr, nc))
            elif occupant == color and (nr, nc) not in visited:
                stack.append((nr, nc))
    return stones, liberties


def _classify_points(grid: list[list[int]]) -> dict[tuple[int, int], str]:
    size = len(grid)
    labels: dict[tuple[int, int], str] = {}
    for row in range(size):
        for col in range(size):
            color = grid[row][col]
            if color == BLACK:
                labels[(row, col)] = "live_b"
            elif color == WHITE:
                labels[(row, col)] = "live_w"

    visited: set[tuple[int, int]] = set()
    for row in range(size):
        for col in range(size):
            if grid[row][col] != EMPTY or (row, col) in visited:
                continue
            region: list[tuple[int, int]] = []
            colors: set[int] = set()
            touches_edge = False
            stack = [(row, col)]
            while stack:
                r, c = stack.pop()
                if (r, c) in visited or grid[r][c] != EMPTY:
                    continue
                visited.add((r, c))
                region.append((r, c))
                if r in (0, size - 1) or c in (0, size - 1):
                    touches_edge = True
                for nr, nc in _neighbors(size, r, c):
                    occupant = grid[nr][nc]
                    if occupant == EMPTY:
                        stack.append((nr, nc))
                    else:
                        colors.add(occupant)
            # 贴边的空块没有被活子完全围住。只把不贴边、且只挨到一种颜色的空块当地。
            if not touches_edge and colors == {BLACK}:
                kind = "territory_b"
            elif not touches_edge and colors == {WHITE}:
                kind = "territory_w"
            else:
                kind = "dame"
            for point in region:
                labels[point] = kind
    return labels


def _capture_dead(grid: list[list[int]], color: int) -> list[tuple[int, int]]:
    size = len(grid)
    visited: set[tuple[int, int]] = set()
    captured: list[tuple[int, int]] = []
    for r in range(size):
        for c in range(size):
            if grid[r][c] != color or (r, c) in visited:
                continue
            stones, liberties = _group(grid, r, c)
            visited.update(stones)
            if liberties:
                continue
            for sr, sc in stones:
                grid[sr][sc] = EMPTY
            captured.extend(stones)
    captured.sort()
    return captured
