"""Health endpoint schemas."""

from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    service: str
    version: str
    docs: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    database: Literal["connected"]
    version: str


class HealthUnavailableResponse(BaseModel):
    status: Literal["unavailable"]
    service: str
    database: Literal["unavailable"]
    version: str
