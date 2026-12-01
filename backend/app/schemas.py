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


class EndpointCreate(BaseModel):
    name: str
    provider: str
    base_url: str
    api_key: str


class EndpointUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None


class EndpointModelCreate(BaseModel):
    name: str
    model_id: str
    temperature: float = 0.2
    max_tokens: int = 16384
    timeout_sec: int = 240
    extra_params: dict | None = None


class SideChoice(BaseModel):
    kind: str
    model_config_id: int | None = None


class GameCreate(BaseModel):
    model_config_id: int | None = None
    board_size: int
    komi: float | None = None
    human_color: str | None = None
    prompt_mode: str
    black: SideChoice | None = None
    white: SideChoice | None = None


class HumanMove(BaseModel):
    coord: str


class DeadStones(BaseModel):
    dead: list[str] = []
