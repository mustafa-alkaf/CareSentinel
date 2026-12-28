"""The signed-in user's own identity."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal
from app.schemas.identity import MeResponse

router = APIRouter(tags=["identity"])


@router.get("/me", response_model=MeResponse)
def me(principal: CurrentPrincipal, request: Request) -> MeResponse:
    """Return the caller's profile and roles as the API sees them."""
    return MeResponse(
        user_id=request.state.user_id,
        subject=principal.subject,
        username=principal.username,
        email=principal.email,
        given_name=principal.given_name,
        family_name=principal.family_name,
        roles=sorted(principal.roles),
    )
