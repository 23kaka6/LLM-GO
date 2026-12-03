import asyncio
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KATAGO_DIR = ROOT / "third_party" / "katago"
KATAGO_EXE = KATAGO_DIR / "katago.exe"
KATAGO_MODEL = KATAGO_DIR / "models" / "kata1-tf3-b11c768-s12382M-d6533M.bin.gz"
KATAGO_CONFIG = KATAGO_DIR / "default_gtp.cfg"
KATAGO_MODEL_ID = "kata1-tf3-b11c768-s12382M-d6533M"
KATAGO_NAME = "KataGo NPU"
DEFAULT_SETTINGS = {
    "device": "NPU",
    "rules": "chinese",
    "max_visits": 100,
    "max_time": 15,
    "num_search_threads": 1,
}


class KataGoError(Exception):
    pass


def katago_available() -> bool:
    return KATAGO_EXE.is_file() and KATAGO_MODEL.is_file() and KATAGO_CONFIG.is_file()


def normalize_settings(extra_params: dict | None) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(extra_params, dict):
        settings.update(extra_params)
    settings["device"] = str(settings["device"]).upper()
    settings["rules"] = str(settings["rules"]).lower()
    if settings["device"] not in {"NPU", "GPU", "CPU"}:
        raise KataGoError("KataGo device 仅支持 NPU、GPU 或 CPU")
    if settings["rules"] != "chinese":
        raise KataGoError("KataGo rules 当前仅支持 chinese，与平台结算规则保持一致")
    for key, minimum, maximum in (
        ("max_visits", 1, 1_000_000),
        ("max_time", 1, 3600),
        ("num_search_threads", 1, 128),
    ):
        try:
            value = int(settings[key])
        except (TypeError, ValueError) as exc:
            raise KataGoError(f"KataGo {key} 必须是整数") from exc
        if not minimum <= value <= maximum:
            raise KataGoError(f"KataGo {key} 必须在 {minimum} 到 {maximum} 之间")
        settings[key] = value
    return settings


def _default_command(device: str = "NPU") -> list[str]:
    provider = "openvino" if device in {"NPU", "GPU"} else "cpu"
    override = f"onnxProvider={provider},logSearchInfo=false"
    if device in {"NPU", "GPU"}:
        override = (
            f"onnxProvider=openvino,onnxOpenVINODeviceType={device},"
            "onnxOpenVINOCacheDir=katago_ov_cache,logSearchInfo=false"
        )
    return [
        str(KATAGO_EXE),
        "gtp",
        "-model",
        str(KATAGO_MODEL),
        "-config",
        str(KATAGO_CONFIG),
        "-override-config",
        override,
    ]


class KataGoEngine:
    """One long-lived GTP process. Each move replays the current game first."""

    def __init__(self, command: list[str] | None = None, cwd: str | None = None) -> None:
        self.command = command or _default_command()
        self.cwd = cwd or str(KATAGO_DIR)
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._stderr_task: asyncio.Task | None = None

    async def generate_move(
        self,
        *,
        size: int,
        komi: float,
        moves: list[tuple[str, str]],
        to_play: str,
        settings: dict | None = None,
    ) -> str:
        config = normalize_settings(settings)
        async with self._lock:
            await self._load_position(size, komi, moves, rules=config["rules"])
            for setting in (
                f"maxVisits {config['max_visits']}",
                f"maxTime {config['max_time']}",
                f"numSearchThreads {config['num_search_threads']}",
            ):
                try:
                    await self._command(f"kata-set-param {setting}")
                except KataGoError:
                    pass
            reply = await self._command(f"genmove {_color(to_play)}")
        token = reply.strip().split()
        if not token:
            raise KataGoError("KataGo 没有返回着法")
        return token[-1].upper()

    async def evaluate(
        self,
        *,
        size: int,
        komi: float,
        moves: list[tuple[str, str]],
        settings: dict | None = None,
    ) -> dict:
        """One raw network evaluation of the current position, from Black's side."""
        config = normalize_settings(settings)
        async with self._lock:
            await self._load_position(size, komi, moves, rules=config["rules"])
            reply = await self._command("kata-raw-nn 0")
        return parse_raw_nn(reply, size)

    async def _load_position(
        self,
        size: int,
        komi: float,
        moves: list[tuple[str, str]],
        *,
        rules: str = "chinese",
    ) -> None:
        await self._ensure()
        await self._command(f"boardsize {size}")
        await self._command("clear_board")
        await self._command(f"komi {komi}")
        try:
            await self._command(f"kata-set-rules {rules}")
        except KataGoError:
            pass
        for color, coord in moves:
            await self._command(f"play {_color(color)} {_vertex(coord)}")

    async def _ensure(self) -> None:
        if self._proc is not None and self._proc.returncode is None:
            return
        self._proc = await asyncio.create_subprocess_exec(
            *self.command,
            cwd=self.cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        while True:
            line = await proc.stderr.readline()
            if not line:
                return

    async def _command(self, command: str) -> str:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise KataGoError("KataGo 未启动")
        proc.stdin.write(f"{command}\n".encode())
        await proc.stdin.drain()
        lines: list[str] = []
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                raise KataGoError("KataGo 已退出")
            text = raw.decode(errors="replace").rstrip("\r\n")
            if text.startswith("=") or text.startswith("?"):
                lines.append(text)
                break
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                raise KataGoError("KataGo 已退出")
            text = raw.decode(errors="replace").rstrip("\r\n")
            if text == "":
                break
            lines.append(text)
        body = "\n".join(lines).strip()
        if body.startswith("?"):
            raise KataGoError(body.lstrip("?").strip() or "KataGo 拒绝了指令")
        if body.startswith("="):
            return body[1:].strip()
        return body


def _color(color: str) -> str:
    return "black" if color.upper() == "B" else "white"


def _vertex(coord: str) -> str:
    token = coord.strip().upper()
    if token == "PASS":
        return "pass"
    return token


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return None if value != value else value


def parse_raw_nn(reply: str, size: int) -> dict:
    """kata-raw-nn reports White's view; ownership rows run from the top edge down."""
    from go_engine.coordinates import point_to_gtp

    lines = [line.strip() for line in reply.splitlines() if line.strip()]
    values: dict[str, float] = {}
    ownership: dict[str, float] = {}
    index = 0
    while index < len(lines):
        parts = lines[index].split()
        name = parts[0]
        if name == "whiteOwnership":
            rows = lines[index + 1 : index + 1 + size]
            for row, text in enumerate(rows):
                cells = text.split()
                for col in range(min(size, len(cells))):
                    owner = _number(cells[col])
                    if owner is not None:
                        ownership[point_to_gtp(row, col, size)] = round(-owner, 3)
            index += 1 + size
            continue
        if len(parts) == 2:
            number = _number(parts[1])
            if number is not None:
                values[name] = number
        index += 1
    white_win = values.get("whiteWin")
    white_lead = values.get("whiteLead")
    if white_win is None or white_lead is None:
        raise KataGoError("KataGo 没有返回局势估计")
    return {
        "black_win_rate": round(1.0 - white_win - values.get("noResult", 0.0), 4),
        "black_lead": round(-white_lead, 2),
        "ownership": ownership,
    }


_engine: KataGoEngine | None = None
_engines: dict[str, KataGoEngine] = {}


def engine() -> KataGoEngine:
    global _engine
    if _engine is None:
        _engine = KataGoEngine()
    return _engine


def engine_for(settings: dict | None = None) -> KataGoEngine:
    config = normalize_settings(settings)
    if config == DEFAULT_SETTINGS:
        return engine()
    if config["device"] not in _engines:
        _engines[config["device"]] = KataGoEngine(_default_command(config["device"]))
    return _engines[config["device"]]


async def ensure_katago_opponent(db: str) -> None:
    if not katago_available():
        return
    from app.database import connect
    from app.model_service import create_model

    conn = await connect(db)
    try:
        row = await (
            await conn.execute(
                """
                SELECT id FROM model_configs
                WHERE provider = 'katago' AND model_id = ? AND is_deleted = 0
                """,
                (KATAGO_MODEL_ID,),
            )
        ).fetchone()
    finally:
        await conn.close()
    if row is not None:
        return
    await create_model(
        db,
        name=KATAGO_NAME,
        provider="katago",
        base_url=str(KATAGO_DIR),
        api_key="local",
        model_id=KATAGO_MODEL_ID,
        temperature=0,
        max_tokens=1,
        timeout_sec=120,
        extra_params=dict(DEFAULT_SETTINGS),
    )
