"""Service-authenticated trigger for the daily AI-log retention pass.

Same shape as `extraction_drain`: a scheduled GitHub workflow calls it
(.github/workflows/privacy-retention.yml), authenticated with the same
operator token. What the pass does is documented in
api/core/ai_log_retention.py.
"""

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import settings
from api.core.ai_log_retention import run_retention
from api.database import get_db

# include_in_schema=False: service-to-service, kept out of the public
# OpenAPI spec and the generated TypeScript clients.
router = APIRouter(prefix="/internal/privacy", tags=["internal"], include_in_schema=False)


@router.post("/retention")
async def ai_log_retention(
    x_grading_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Run one retention pass; report how many calls it de-identified and
    how many had their text deleted for opted-in schools. 500, with the
    same counts, when a school, a person or a stored prompt failed (the others still went through)."""
    token = settings.grading_drain_token
    if not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retention job not configured",
        )
    supplied = (x_grading_token or "").encode("utf-8")
    if not secrets.compare_digest(supplied, token.encode("utf-8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    counts = await run_retention(db)
    if counts["schools_failed"] or counts["unschooled_failed"] or counts["prompts_failed"]:
        # The rest of the pass is done and committed; fail loudly so the
        # workflow goes red on what it couldn't finish.
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=counts)
    return counts
