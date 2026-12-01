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
        header = "   " + "".join(f" {ch} " for ch in COLUMNS[: self.size])
        lines = [header.rstrip()]
        for row in range(self.size):
            cells = []
            for col in range(self.size):
                glyph = glyphs[self.grid[row][col]]
                if last_move == (row, col):
                    cells.append(f"({glyph})")
                else:
                    cells.append(f" {glyph} ")
            rank = self.size - row
            lines.append(f"{rank:>2} " + "".join(cells) + f" {rank}")
        return "\n".join(lines)

    def tactical_summary(
        self,
        to_play: int,
        last_move: tuple[int, int] | None = None,
        local_radius: int = 3,
    ) -> str:
        black_coords: list[str] = []
        white_coords: list[str] = []
        for row in range(self.size):
            for col in range(self.size):
                cell = self.grid[row][col]
                if cell == BLACK:
                    black_coords.append(point_to_gtp(row, col, self.size))
                elif cell == WHITE:
                    white_coords.append(point_to_gtp(row, col, self.size))
        if not black_coords and not white_coords:
            return ""

        opp = _opponent(to_play)
        sections: list[str] = [
            f"- 盘面活子（共 {len(black_coords) + len(white_coords)} 子）："
            f"黑(X) {len(black_coords)} 子 [{', '.join(black_coords) if black_coords else '无'}]；"
            f"白(O) {len(white_coords)} 子 [{', '.join(white_coords) if white_coords else '无'}]"
        ]

        # Collect all groups with <= 3 liberties for tactical clarity
        visited: set[tuple[int, int]] = set()
        urgent_opp: list[tuple[int, int, list[str], list[str]]] = []
        urgent_own: list[tuple[int, int, list[str], list[str]]] = []
        one_lib_opp_libs: set[tuple[int, int]] = set()
        for row in range(self.size):
            for col in range(self.size):
                color = self.grid[row][col]
                if color == EMPTY or (row, col) in visited:
                    continue
                stones, liberties = _group(self.grid, row, col)
                visited.update(stones)
                lib_count = len(liberties)
                if color == opp and lib_count == 1:
                    one_lib_opp_libs.update(liberties)
                if lib_count <= 3:
                    stone_labels = [point_to_gtp(r, c, self.size) for r, c in sorted(stones)]
                    lib_labels = [point_to_gtp(r, c, self.size) for r, c in sorted(liberties)]
                    entry = (lib_count, -len(stones), stone_labels, lib_labels)
                    if color == opp:
                        urgent_opp.append(entry)
                    else:
                        urgent_own.append(entry)

        urgent_opp.sort()
        urgent_own.sort()

        tactical_lines: list[str] = []
        opp_name = "黑" if opp == BLACK else "白"
        own_name = "黑" if to_play == BLACK else "白"
        for lib_count, _neg_n, stones_lbl, libs_lbl in urgent_opp[:8]:
            tag = "可直接提子" if lib_count == 1 else f"紧气({lib_count}气)"
            shown_stones = ", ".join(stones_lbl[:6]) + ("..." if len(stones_lbl) > 6 else "")
            tactical_lines.append(
                f"  · 【对方{opp_name}块·{tag}】[{shown_stones}]（{len(stones_lbl)}子），气点：[{', '.join(libs_lbl)}]"
            )
        for lib_count, _neg_n, stones_lbl, libs_lbl in urgent_own[:8]:
            tag = "被叫吃(1气)" if lib_count == 1 else f"紧气({lib_count}气)"
            shown_stones = ", ".join(stones_lbl[:6]) + ("..." if len(stones_lbl) > 6 else "")
            tactical_lines.append(
                f"  · 【己方{own_name}块·{tag}】[{shown_stones}]（{len(stones_lbl)}子），气点：[{', '.join(libs_lbl)}]"
            )
        if tactical_lines:
            sections.append("- 紧气与叫吃情报（≤3气）：\n" + "\n".join(tactical_lines))

        # Detect current ko/superko forbidden points among candidate captures
        ko_points: list[str] = []
        for r, c in sorted(one_lib_opp_libs):
            if self.grid[r][c] != EMPTY:
                continue
            try:
                self.clone().play(to_play, r, c)
            except IllegalMove as exc:
                if exc.error_type == "ko_violation":
                    ko_points.append(point_to_gtp(r, c, self.size))
        if ko_points:
            sections.append(f"- 当前打劫禁着点（不可落子）：[{', '.join(ko_points)}]")

        # Render local zoomed window around last_move on larger boards
        if last_move is not None and self.size > 9:
            lr, lc = last_move
            r0 = max(0, lr - local_radius)
            r1 = min(self.size - 1, lr + local_radius)
            c0 = max(0, lc - local_radius)
            c1 = min(self.size - 1, lc + local_radius)
            glyphs = {EMPTY: ".", BLACK: "X", WHITE: "O"}
            local_header = "   " + "".join(f" {COLUMNS[c]} " for c in range(c0, c1 + 1)).rstrip()
            local_lines = [local_header]
            for r in range(r0, r1 + 1):
                row_cells = []
                for c in range(c0, c1 + 1):
                    g = glyphs[self.grid[r][c]]
                    row_cells.append(f"({g})" if (r, c) == last_move else f" {g} ")
                rank = self.size - r
                local_lines.append(f"{rank:>2} " + "".join(row_cells) + f" {rank}")
            last_coord = point_to_gtp(lr, lc, self.size)
            sections.append(
                f"- 上一手 {last_coord} 周边局部视野：\n" + "\n".join(local_lines)
            )

        return "\n".join(sections)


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
            stack = [(row, col)]
            while stack:
                r, c = stack.pop()
                if (r, c) in visited or grid[r][c] != EMPTY:
                    continue
                visited.add((r, c))
                region.append((r, c))
                for nr, nc in _neighbors(size, r, c):
                    occupant = grid[nr][nc]
                    if occupant == EMPTY:
                        stack.append((nr, nc))
                    else:
                        colors.add(occupant)
            if colors == {BLACK}:
                kind = "territory_b"
            elif colors == {WHITE}:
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
