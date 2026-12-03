from typing import Annotated

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class PollerSettings(BaseModel):
    batch_size: Annotated[int, Field(ge=1, le=500)] = 25
    poll_seconds: Annotated[int, Field(ge=1, le=120)] = 5


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SHIP_",
        env_nested_delimiter="__",
        hide_input_in_errors=True,
    )

    queue: Annotated[str, Field(min_length=1)] = "shipment-local"
    poller: PollerSettings = Field(default_factory=PollerSettings)
    access_token: Annotated[SecretStr, Field(min_length=1)]
