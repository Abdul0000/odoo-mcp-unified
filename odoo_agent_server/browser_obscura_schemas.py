"""Narrow connector envelope for the dedicated Obscura browser process."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BrowserObscuraRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(description="Use help to list actions, navigate with arguments.url and request_id, then snapshot or screenshot. Short names and browser_* names both work.")
    arguments: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = Field(default=None, min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
