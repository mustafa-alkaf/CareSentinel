"""Safe platform metadata responses."""

from pydantic import BaseModel


class PlatformStats(BaseModel):
    symptoms: int
    conditions: int
    medications: int


class PlatformResponse(BaseModel):
    application_name: str
    api_version: str
    environment: str
    enabled_modules: list[str]
    model: dict[str, str | None]
    dataset: dict[str, str | None]
    disclaimer: dict[str, str]
    statistics: PlatformStats
    clinic_timezone: str
