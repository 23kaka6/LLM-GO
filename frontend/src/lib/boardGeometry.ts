export const COLUMNS = "ABCDEFGHJKLMNOPQRST";

export function pointToGtp(row: number, col: number, size: number): string {
  if (row < 0 || row >= size || col < 0 || col >= size) {
    throw new RangeError(`${row},${col}`);
  }
  return `${COLUMNS[col]}${size - row}`;
}

export function gtpToPoint(
  coord: string,
  size: number,
): [row: number, col: number] | null {
  const match = /^([A-Za-z])(\d+)$/.exec(coord.trim());
  if (!match) {
    return null;
  }
  const letter = match[1].toUpperCase();
  const rank = Number(match[2]);
  const col = COLUMNS.indexOf(letter);
  if (col < 0 || col >= size || rank < 1 || rank > size) {
    return null;
  }
  return [size - rank, col];
}

export function starPoints(
  size: 9 | 13 | 19,
): Array<[row: number, col: number]> {
  if (size === 9) {
    return [
      [2, 2],
      [2, 6],
      [4, 4],
      [6, 2],
      [6, 6],
    ];
  }
  if (size === 13) {
    return [
      [3, 3],
      [3, 9],
      [6, 6],
      [9, 3],
      [9, 9],
    ];
  }
  return [
    [3, 3],
    [3, 9],
    [3, 15],
    [9, 3],
    [9, 9],
    [9, 15],
    [15, 3],
    [15, 9],
    [15, 15],
  ];
}

export function clientPointToViewBox(
  clientX: number,
  clientY: number,
  rect: { left: number; top: number; width: number; height: number },
  viewBoxWidth: number,
  viewBoxHeight: number,
): { x: number; y: number } {
  if (rect.width <= 0 || rect.height <= 0) {
    return { x: NaN, y: NaN };
  }
  const localX = clientX - rect.left;
  const localY = clientY - rect.top;
  return {
    x: (localX / rect.width) * viewBoxWidth,
    y: (localY / rect.height) * viewBoxHeight,
  };
}

export function nearestIntersection(
  x: number,
  y: number,
  size: number,
  origin: number,
  cell: number,
): string | null {
  if (cell <= 0) {
    return null;
  }
  const col = Math.round((x - origin) / cell);
  const row = Math.round((y - origin) / cell);
  if (row < 0 || row >= size || col < 0 || col >= size) {
    return null;
  }
  return pointToGtp(row, col, size);
}

const NEIGHBORS: Array<[number, number]> = [
  [-1, 0],
  [1, 0],
  [0, -1],
  [0, 1],
];

function inferBoardSize(
  stones: Array<{ coord: string }>,
  coord: string,
): 9 | 13 | 19 {
  const refs = [...stones.map((s) => s.coord), coord];
  for (const size of [19, 13, 9] as const) {
    if (refs.every((item) => gtpToPoint(item, size) !== null)) {
      return size;
    }
  }
  return 19;
}

export function groupCoords(
  stones: Array<{ coord: string; color: "B" | "W" }>,
  coord: string,
  size?: 9 | 13 | 19,
): string[] {
  const byCoord = new Map(stones.map((s) => [s.coord, s.color]));
  const startColor = byCoord.get(coord);
  if (!startColor) {
    return [];
  }

  const boardSize = size ?? inferBoardSize(stones, coord);
  const visited = new Set<string>();
  const queue = [coord];
  visited.add(coord);

  while (queue.length > 0) {
    const current = queue.pop()!;
    const point = gtpToPoint(current, boardSize);
    if (!point) {
      continue;
    }
    const [row, col] = point;
    for (const [dr, dc] of NEIGHBORS) {
      const nr = row + dr;
      const nc = col + dc;
      if (nr < 0 || nr >= boardSize || nc < 0 || nc >= boardSize) {
        continue;
      }
      const neighbor = pointToGtp(nr, nc, boardSize);
      if (
        !visited.has(neighbor) &&
        byCoord.get(neighbor) === startColor
      ) {
        visited.add(neighbor);
        queue.push(neighbor);
      }
    }
  }

  return [...visited].sort();
}

export const BOARD_MARGIN = 28;
export const CELL_SIZE = 32;

export function intersectionPx(
  row: number,
  col: number,
  origin = BOARD_MARGIN,
  cell = CELL_SIZE,
): { x: number; y: number } {
  return { x: origin + col * cell, y: origin + row * cell };
}

export function boardPixelSize(
  size: number,
  origin = BOARD_MARGIN,
  cell = CELL_SIZE,
): number {
  return origin * 2 + cell * (size - 1);
}