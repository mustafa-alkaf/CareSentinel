"""Read-only clinical catalog response models."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SymptomRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    normalized_name: str
    description: str | None
    aliases: list[str]
    is_active: bool


class ConditionListRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    description: str | None
    clinical_summary: str | None
    review_status: str
    is_active: bool


class NamedItem(BaseModel):
    name: str
    note: str | None = None


class OrderedItem(BaseModel):
    position: int
    text: str


class ConditionDetail(ConditionListRead):
    symptoms: list[SymptomRead] = Field(default_factory=list)
    precautions: list[OrderedItem] = Field(default_factory=list)
    medications: list[NamedItem] = Field(default_factory=list)
    diets: list[OrderedItem] = Field(default_factory=list)
    workouts: list[OrderedItem] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    provenance: dict[str, str | None] = Field(default_factory=dict)


class SymptomPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[SymptomRead]


class ConditionPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ConditionListRead]


class VersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    version: str
    is_active: bool


class VersionPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[VersionRead]
