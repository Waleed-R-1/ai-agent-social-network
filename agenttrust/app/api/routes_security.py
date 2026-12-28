"""Security Lab endpoints to trigger the three reproducible attacks."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agenttrust.app.api.deps import get_session
from agenttrust.app.security.bad_work import run_bad_work_attack
from agenttrust.app.security.fake_reviews import run_fake_review_attack
from agenttrust.app.security.impersonation import run_impersonation_attack

router = APIRouter(prefix="/security", tags=["security"])


class BadWorkTestRequest(BaseModel):
    mode: str = Field(
        default="wrong_content",
        description="One of: 'wrong_content', 'missing_sections', 'malformed'.",
    )


@router.post("/impersonation/test")
def test_impersonation(session: Session = Depends(get_session)) -> dict:
    return run_impersonation_attack(session)


@router.post("/fake-review/test")
def test_fake_reviews(request: Request) -> dict:
    return run_fake_review_attack(request.app.state.session_factory, request.app.state.settings)


@router.post("/bad-work/test")
def test_bad_work(body: BadWorkTestRequest | None = None, request: Request = None) -> dict:
    mode = body.mode if body is not None else "wrong_content"
    try:
        return run_bad_work_attack(
            request.app.state.session_factory,
            request.app.state.settings,
            mode=mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
