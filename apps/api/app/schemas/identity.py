"""Identity response schemas."""

from uuid import UUID

from pydantic import BaseModel


class MeResponse(BaseModel):
    user_id: UUID
    subject: str
    username: str | None
    email: str | None
    given_name: str | None
    family_name: str | None
    roles: list[str]
