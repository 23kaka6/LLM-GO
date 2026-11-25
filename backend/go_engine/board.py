from go_engine.coordinates import gtp_to_point

EMPTY, BLACK, WHITE = 0, 1, 2

_DETAILS = {
    "occupied": "该交叉点已有棋子",
    "suicide": "禁入点（自杀）",
    "ko_violation": "全局同形禁着（打劫）",
}

_DELTAS = ((-1, 0), (1, 0), (0, -1), (0, 1))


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
