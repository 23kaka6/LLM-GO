import { useCallback, useMemo, useState, type ReactNode } from "react";

import {
  BOARD_MARGIN,
  CELL_SIZE,
  COLUMNS,
  boardPixelSize,
  clientPointToViewBox,
  gtpToPoint,
  intersectionPx,
  nearestIntersection,
  starPoints,
} from "../lib/boardGeometry";

const BOARD_FILL = "#e6d2ad";
const LINE_COLOR = "#3f2f22";
const BLACK_STONE = "#171717";
const WHITE_STONE = "#f8f5ef";

export type TerritoryKind =
  | "territory_b"
  | "territory_w"
  | "dame"
  | "live_b"
  | "live_w"
  | "dead";

export type GoBoardProps = {
  size: 9 | 13 | 19;
  stones: Array<{ coord: string; color: "B" | "W" }>;
  lastMove?: string | null;
  mode?: "play" | "score";
  deadCoords?: string[];
  territory?: Record<string, TerritoryKind>;
  nextColor?: "B" | "W";
  showCoords?: boolean;
  moveNumbers?: Record<string, number>;
  onPlace?: (coord: string) => void;
  onToggleDead?: (coord: string) => void;
  className?: string;
  fit?: boolean;
};

function columnLabel(col: number): string {
  return COLUMNS[col] ?? "";
}

export default function GoBoard({
  size,
  stones,
  lastMove = null,
  mode = "play",
  deadCoords = [],
  territory = {},
  nextColor = "B",
  showCoords = true,
  moveNumbers = {},
  onPlace,
  onToggleDead,
  className,
  fit = false,
}: GoBoardProps) {
  const [hoverCoord, setHoverCoord] = useState<string | null>(null);

  const stoneByCoord = useMemo(
    () => new Map(stones.map((s) => [s.coord, s.color])),
    [stones],
  );
  const deadSet = useMemo(() => new Set(deadCoords), [deadCoords]);
  const dimension = boardPixelSize(size);
  const stars = starPoints(size);

  const handlePointer = useCallback(
    (clientX: number, clientY: number, rect: DOMRect, place: boolean) => {
      const { x, y } = clientPointToViewBox(
        clientX,
        clientY,
        rect,
        dimension,
        dimension,
      );
      const coord = nearestIntersection(
        x,
        y,
        size,
        BOARD_MARGIN,
        CELL_SIZE,
      );
      if (!coord) {
        setHoverCoord(null);
        return;
      }
      if (place) {
        const occupied = stoneByCoord.has(coord);
        if (mode === "score") {
          if (occupied) {
            onToggleDead?.(coord);
          }
        } else if (!occupied) {
          onPlace?.(coord);
        }
        return;
      }
      if (mode === "score") {
        setHoverCoord(null);
        return;
      }
      if (stoneByCoord.has(coord)) {
        setHoverCoord(null);
        return;
      }
      setHoverCoord(coord);
    },
    [dimension, mode, onPlace, onToggleDead, size, stoneByCoord],
  );

  const gridLines = [];
  for (let i = 0; i < size; i += 1) {
    const start = intersectionPx(0, i);
    const end = intersectionPx(size - 1, i);
    gridLines.push(
      <line
        key={`v-${i}`}
        x1={start.x}
        y1={start.y}
        x2={end.x}
        y2={end.y}
        stroke={LINE_COLOR}
        strokeWidth={1}
      />,
    );
    const startH = intersectionPx(i, 0);
    const endH = intersectionPx(i, size - 1);
    gridLines.push(
      <line
        key={`h-${i}`}
        x1={startH.x}
        y1={startH.y}
        x2={endH.x}
        y2={endH.y}
        stroke={LINE_COLOR}
        strokeWidth={1}
      />,
    );
  }

  const territoryMarks = Object.entries(territory).flatMap(([coord, kind]) => {
    if (kind !== "territory_b" && kind !== "territory_w") {
      return [];
    }
    const pt = gtpToPoint(coord, size);
    if (!pt || stoneByCoord.has(coord)) {
      return [];
    }
    const { x, y } = intersectionPx(pt[0], pt[1]);
    const fill = kind === "territory_b" ? BLACK_STONE : WHITE_STONE;
    return [
      <circle
        key={`terr-${coord}`}
        cx={x}
        cy={y}
        r={CELL_SIZE * 0.42}
        fill={fill}
        opacity={0.22}
      />,
    ];
  });

  const starMarks = stars.map(([row, col]) => {
    const { x, y } = intersectionPx(row, col);
    return (
      <circle
        key={`star-${row}-${col}`}
        cx={x}
        cy={y}
        r={size === 9 ? 3.2 : 3.6}
        fill={LINE_COLOR}
      />
    );
  });

  const coordLabels: ReactNode[] = [];
  if (showCoords) {
    for (let col = 0; col < size; col += 1) {
      const label = columnLabel(col);
      const top = intersectionPx(0, col);
      const bottom = intersectionPx(size - 1, col);
      coordLabels.push(
        <text
          key={`col-top-${col}`}
          x={top.x}
          y={top.y - 14}
          textAnchor="middle"
          className="select-none fill-[#3f2f22] text-[11px] font-medium"
        >
          {label}
        </text>,
        <text
          key={`col-bottom-${col}`}
          x={bottom.x}
          y={bottom.y + 18}
          textAnchor="middle"
          className="select-none fill-[#3f2f22] text-[11px] font-medium"
        >
          {label}
        </text>,
      );
    }
    for (let row = 0; row < size; row += 1) {
      const rank = size - row;
      const left = intersectionPx(row, 0);
      const right = intersectionPx(row, size - 1);
      coordLabels.push(
        <text
          key={`row-left-${row}`}
          x={left.x - 14}
          y={left.y + 4}
          textAnchor="middle"
          className="select-none fill-[#3f2f22] text-[11px] font-medium"
        >
          {rank}
        </text>,
        <text
          key={`row-right-${row}`}
          x={right.x + 14}
          y={right.y + 4}
          textAnchor="middle"
          className="select-none fill-[#3f2f22] text-[11px] font-medium"
        >
          {rank}
        </text>,
      );
    }
  }

  const stoneNodes = stones.map(({ coord, color }) => {
    const pt = gtpToPoint(coord, size);
    if (!pt) {
      return null;
    }
    const { x, y } = intersectionPx(pt[0], pt[1]);
    const fill = color === "B" ? BLACK_STONE : WHITE_STONE;
    const isLast = lastMove === coord;
    const isDead = deadSet.has(coord);
    const number = moveNumbers[coord];

    return (
      <g key={coord}>
        <circle cx={x} cy={y} r={CELL_SIZE * 0.46} fill={fill} />
        {isLast ? (
          <rect
            x={x - CELL_SIZE * 0.3}
            y={y - CELL_SIZE * 0.3}
            width={CELL_SIZE * 0.6}
            height={CELL_SIZE * 0.6}
            fill="none"
            stroke={color === "B" ? "#f8f5ef" : "#171717"}
            strokeWidth={2}
          />
        ) : null}
        {number ? (
          <text
            x={x}
            y={y + 4}
            textAnchor="middle"
            className="select-none text-[11px] font-semibold"
            fill={color === "B" ? WHITE_STONE : BLACK_STONE}
          >
            {number}
          </text>
        ) : null}
        {isDead ? (
          <g stroke="#c53030" strokeWidth={2.5} strokeLinecap="round">
            <line
              x1={x - CELL_SIZE * 0.32}
              y1={y - CELL_SIZE * 0.32}
              x2={x + CELL_SIZE * 0.32}
              y2={y + CELL_SIZE * 0.32}
            />
            <line
              x1={x + CELL_SIZE * 0.32}
              y1={y - CELL_SIZE * 0.32}
              x2={x - CELL_SIZE * 0.32}
              y2={y + CELL_SIZE * 0.32}
            />
          </g>
        ) : null}
      </g>
    );
  });

  let hoverStone: ReactNode = null;
  if (hoverCoord && mode === "play") {
    const pt = gtpToPoint(hoverCoord, size);
    if (pt) {
      const { x, y } = intersectionPx(pt[0], pt[1]);
      const fill = nextColor === "B" ? BLACK_STONE : WHITE_STONE;
      hoverStone = (
        <circle
          cx={x}
          cy={y}
          r={CELL_SIZE * 0.46}
          fill={fill}
          opacity={0.42}
        />
      );
    }
  }

  return (
    <svg
      role="img"
      aria-label={`${size}路围棋棋盘`}
      viewBox={`0 0 ${dimension} ${dimension}`}
      className={className}
      style={{
        display: "block",
        width: fit ? "min(100cqw, 100cqh)" : "min(100%, 36rem, calc(100svh - 14rem))",
        height: "auto",
        maxWidth: "100%",
        maxHeight: "100%",
        marginInline: "auto",
        touchAction: "none",
      }}
      onMouseLeave={() => setHoverCoord(null)}
      onMouseMove={(event) => {
        const rect = event.currentTarget.getBoundingClientRect();
        handlePointer(event.clientX, event.clientY, rect, false);
      }}
      onClick={(event) => {
        const rect = event.currentTarget.getBoundingClientRect();
        handlePointer(event.clientX, event.clientY, rect, true);
      }}
    >
      <rect width={dimension} height={dimension} fill={BOARD_FILL} rx={4} />
      {territoryMarks}
      {gridLines}
      {starMarks}
      {coordLabels}
      {stoneNodes}
      {hoverStone}
    </svg>
  );
}