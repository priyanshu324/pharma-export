"""Private catalogue gate. Catalogue data endpoints added in later phases must
depend on `require_catalogue_access` too."""

from typing import Annotated

from fastapi import APIRouter, Depends

from ..deps import Auth, require_catalogue_access

router = APIRouter(prefix="/api/catalogue", tags=["catalogue"])


@router.get("/access")
async def catalogue_access(auth: Annotated[Auth, Depends(require_catalogue_access)]) -> dict:
    return {"access": True, "role": auth.role}
