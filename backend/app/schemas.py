from pydantic import BaseModel


class ModelCreate(BaseModel):
    name: str
    provider: str
    base_url: str
    api_key: str
    model_id: str
    temperature: float = 0.2
    max_tokens: int = 4096
    timeout_sec: int = 120
    extra_params: dict | None = None


class ModelUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_id: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_sec: int | None = None
    extra_params: dict | None = None


class GameCreate(BaseModel):
    model_config_id: int
    board_size: int
    komi: float | None = None
    human_color: str
    prompt_mode: str


class HumanMove(BaseModel):
    coord: str


class DeadStones(BaseModel):
    dead: list[str] = []
