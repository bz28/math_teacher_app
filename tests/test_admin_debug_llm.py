"""Tests for POST /v1/admin/llm-calls/{id}/debug — the admin debug-agent button.

Covers the admin gate, the not-configured / not-found paths, and that a valid
admin click fires a GitHub `repository_dispatch` with the call's payload (the
GitHub call is mocked — no network).
"""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from api.config import settings
from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.llm_call import LLMCall
from api.models.user import User
from api.routes import admin_llm
from tests.conftest import auth_headers


async def _seed() -> tuple[str, str, str]:
    """An admin, a non-admin student, and one LLM call. Returns their ids."""
    async with get_session_factory()() as s:
        await s.execute(text("TRUNCATE TABLE llm_calls, users RESTART IDENTITY CASCADE"))
        admin = User(email=f"a_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=99, role="admin", name="A")
        student = User(email=f"s_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                       grade_level=8, role="student", name="S")
        s.add_all([admin, student])
        await s.flush()
        # A teacher-authoring call (question-bank generation, made by an
        # admin): the only kind the button may send to the public repo.
        call = LLMCall(
            function="generate_questions", model="claude-sonnet-4-6", user_id=admin.id,
            input_tokens=10, output_tokens=20, latency_ms=100.0, cost_usd=0.01,
            input_text="problem text", output_text=r'{"steps":["$\frac{1}{2}$"]}',
        )
        s.add(call)
        await s.flush()
        ids = (str(admin.id), str(student.id), str(call.id))
        await s.commit()
    return ids


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    # Feature on by default for these tests; individual tests override.
    monkeypatch.setattr(settings, "github_dispatch_token", "ghp_test")
    monkeypatch.setattr(settings, "github_repo", "owner/repo")


async def test_non_admin_forbidden(client: AsyncClient) -> None:
    _, student_id, call_id = await _seed()
    token = create_access_token(student_id, "student")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))
    assert r.status_code == 403


async def test_not_configured_returns_503(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    admin_id, _, call_id = await _seed()
    monkeypatch.setattr(settings, "github_dispatch_token", "")
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))
    assert r.status_code == 503


async def test_unknown_call_404(client: AsyncClient) -> None:
    admin_id, _, _ = await _seed()
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{uuid.uuid4()}/debug", headers=auth_headers(token))
    assert r.status_code == 404


async def test_dispatch_payload(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    admin_id, _, call_id = await _seed()
    captured: dict[str, object] = {}

    async def fake_dispatch(payload: dict[str, object]) -> int:
        captured["payload"] = payload
        return 204

    monkeypatch.setattr(admin_llm, "_github_dispatch", fake_dispatch)
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))

    assert r.status_code == 200
    assert r.json()["status"] == "dispatched"
    payload = captured["payload"]
    assert payload["call_id"] == call_id
    assert payload["function"] == "generate_questions"
    assert r"\frac" in payload["output_text"]


async def test_dispatch_rejected_returns_502(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    admin_id, _, call_id = await _seed()

    async def fake_dispatch(payload: dict[str, object]) -> int:
        return 401  # bad token

    monkeypatch.setattr(admin_llm, "_github_dispatch", fake_dispatch)
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))
    assert r.status_code == 502


async def test_llm_calls_response_exposes_repo(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # The dashboard builds the "Debug results" back-link from repo + call id.
    admin_id, _, _ = await _seed()
    monkeypatch.setattr(settings, "github_repo", "owner/repo")
    token = create_access_token(admin_id, "admin")
    r = await client.get("/v1/admin/llm-calls", headers=auth_headers(token))
    assert r.status_code == 200
    assert r.json()["repo"] == "owner/repo"


async def test_debug_dispatch_marks_call_debugged(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # So the dashboard shows the "Debug results" link only for calls actually
    # debugged. The stamp persists in the call's metadata.
    admin_id, _, call_id = await _seed()

    async def fake_dispatch(payload: dict[str, object]) -> int:
        return 204

    monkeypatch.setattr(admin_llm, "_github_dispatch", fake_dispatch)
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))
    assert r.status_code == 200
    async with get_session_factory()() as s:
        call = (await s.execute(select(LLMCall).where(LLMCall.id == uuid.UUID(call_id)))).scalar_one()
        assert call.call_metadata and "debug_dispatched_at" in call.call_metadata


async def _seed_call(**fields: object) -> str:
    async with get_session_factory()() as s:
        call = LLMCall(
            model="claude-sonnet-4-6", input_tokens=1, output_tokens=1,
            latency_ms=1.0, cost_usd=0.0, input_text="student work", output_text="x",
            **fields,
        )
        s.add(call)
        await s.commit()
        return str(call.id)


@pytest.mark.parametrize("case", [
    "student_function",  # tutoring/grading/integrity: can hold student work
    "student_user",      # an authoring function, but run by a student
    "no_user",           # user deleted or de-identified: can't vouch for it
])
async def test_student_data_never_dispatched(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    # The repo is public: a call that can carry a student's work, chat or name
    # must be refused before anything is sent to GitHub, and the list must
    # tell the dashboard to grey the button out.
    admin_id, student_id, _ = await _seed()
    fields = {
        "student_function": {"function": "integrity_agent", "user_id": uuid.UUID(admin_id)},
        "student_user": {"function": "generate_questions", "user_id": uuid.UUID(student_id)},
        "no_user": {"function": "generate_questions"},
    }[case]
    call_id = await _seed_call(**fields)
    sent: list[object] = []

    async def fake_dispatch(payload: dict[str, object]) -> int:
        sent.append(payload)
        return 204

    monkeypatch.setattr(admin_llm, "_github_dispatch", fake_dispatch)
    token = create_access_token(admin_id, "admin")
    r = await client.post(f"/v1/admin/llm-calls/{call_id}/debug", headers=auth_headers(token))
    assert r.status_code == 409
    assert "student data" in r.json()["detail"]
    assert sent == []

    listed = await client.get("/v1/admin/llm-calls", headers=auth_headers(token))
    row = next(c for c in listed.json()["calls"] if c["id"] == call_id)
    assert row["debuggable"] is False


@pytest.mark.parametrize("link", ["session_id", "submission_id"])
def test_session_or_submission_link_blocks_debug(link: str) -> None:
    # Even a teacher-authoring function is refused once it's tied to a
    # student's session or submission.
    call = LLMCall(function="generate_questions", **{link: uuid.uuid4()})
    assert admin_llm._is_debuggable(call, "teacher") is False
    assert admin_llm._is_debuggable(LLMCall(function="generate_questions"), "teacher") is True


async def test_teacher_authoring_call_listed_as_debuggable(client: AsyncClient) -> None:
    admin_id, _, call_id = await _seed()
    token = create_access_token(admin_id, "admin")
    listed = await client.get("/v1/admin/llm-calls", headers=auth_headers(token))
    row = next(c for c in listed.json()["calls"] if c["id"] == call_id)
    assert row["debuggable"] is True
