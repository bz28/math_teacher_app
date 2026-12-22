import os

# Set test environment variables before importing anything else
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://mathapp:mathapp@localhost:5432/mathapp_test")
os.environ.setdefault("JWT_SECRET", "test-secret-key")
# CLAUDE_API_KEY: not set here — reads from .env locally, from env vars in CI
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SENTRY_DSN", "")
os.environ.setdefault("JWT_REFRESH_GRACE_PERIOD_SECONDS", "0")

from tests.xdist_db import worker_database_url

# Under pytest-xdist each worker gets a database of its own (see the module).
os.environ["DATABASE_URL"] = worker_database_url(os.environ["DATABASE_URL"])

import base64
import io
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import event, text

from api.core.auth import create_access_token, hash_password
from api.core.background_tasks import wait_for_running
from api.core.cost_tracker import cost_tracker
from api.core.graph_checklist import drain_checklist_tasks
from api.core.llm_client import _circuit
from api.core.reteach_reasons import drain_refresh_tasks as drain_reasons_kicks
from api.database import Base, get_engine, get_session_factory
from api.main import app
from api.models.assignment import Assignment, AssignmentSection
from api.models.course import Course, CourseTeacher
from api.models.llm_call import LLMCall  # noqa: F401 — register models with Base
from api.models.question_bank import QuestionBankItem
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.session import Session  # noqa: F401 — register models with Base
from api.models.unit import Unit
from api.models.user import User
from api.routes.school_student_practice import drain_integrity_background_tasks


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """The backend for tests marked anyio, at session scope. anyio's own
    default is module-scoped; when pytest loads the anyio plugin after
    pytest-asyncio (plugin order isn't fixed between runs), the session
    fixtures below set up inside an anyio test then request it from a
    session-scoped request and every test on that worker errors with
    ScopeMismatch. Session scope matches the session loop they all share."""
    return "asyncio"


@pytest.fixture(scope="session", autouse=True)
async def setup_db() -> None:
    """Create tables (if missing) and truncate before the test session.

    In CI, migrations run first via `alembic upgrade head`, so tables already
    exist.  We drop with CASCADE to handle circular FKs (schools <-> users),
    then recreate via metadata so tests always start from a clean schema.
    """
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    async with get_session_factory()() as session:
        await session.execute(text("TRUNCATE TABLE sessions, refresh_tokens, users CASCADE"))
        await session.commit()


@pytest.fixture(scope="session")
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ── Shared school-student fixtures (used by multiple test files) ──

def _blank_page_png() -> str:
    buf = io.BytesIO()
    Image.new("L", (600, 450), 255).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# A blank page PNG for tests that send a homework photo to the submit
# endpoint — real pixels, and above the server's MIN_PAGE_LONG_EDGE.
PAGE_PNG = _blank_page_png()


async def stored_pages(files: list[dict[str, Any]] | None) -> list[str]:
    """The base64 of each page a row stores, read back from the photo
    store (the row holds keys, not bytes)."""
    from api.core import photo_store

    return [p["data"] for p in await photo_store.load_pages(files)]


async def served_pages(client: AsyncClient, files: list[dict[str, Any]]) -> list[str]:
    """The base64 of each page a response serves, fetched from its URL —
    in tests, the signed dev route the local photo store hands out."""
    from api.config import settings

    out = []
    for f in files:
        r = await client.get(f["url"].removeprefix(settings.photo_local_base_url))
        assert r.status_code == 200, f["url"]
        out.append(base64.b64encode(r.content).decode("ascii"))
    return out


def auth_headers(token: str) -> dict[str, str]:
    """Build a Bearer Authorization header for an access token."""
    return {"Authorization": f"Bearer {token}"}


async def add_course_teacher(s: Any, course: Course) -> User:
    """A teacher on `course` (authorized, like every test teacher), so its
    first student may join (api/core/school_authorization.py)."""
    teacher = User(email=f"ct_{uuid.uuid4().hex[:8]}@t.com", password_hash="x", grade_level=12,
                   role="teacher", name="Course Teacher")
    s.add(teacher)
    await s.flush()
    s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
    return teacher


async def make_join_code() -> str:
    """A fresh, open class join code, for tests that sign a student up.

    /auth/register is invite-only (RegisterRequest.enforce_invite_only_signup),
    so a student signup needs a code. The course has no school, so nothing
    leaks into the schools table between runs.
    """
    code = f"T{uuid.uuid4().hex[:7].upper()}"
    async with get_session_factory()() as s:
        course = Course(name=f"Signup course {code}", subject="math")
        teacher = User(email=f"jc_{code.lower()}@t.com", password_hash="x", grade_level=12,
                       role="teacher", name="Code Teacher")
        s.add_all([course, teacher])
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        s.add(Section(course_id=course.id, name="Period 1", join_code=code))
        await s.commit()
    return code


async def make_teacher_invite(email: str) -> str:
    """A pending teacher invite for `email` at a fresh school; returns its token.

    The only way a teacher can sign up: /auth/register refuses teacher
    signups without one.
    """
    from datetime import timedelta

    from api.models.school import School
    from api.models.teacher_invite import TeacherInvite

    tag = uuid.uuid4().hex[:8]
    token = f"invite-{tag}"
    async with get_session_factory()() as s:
        admin = User(
            email=f"invite_admin_{tag}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="admin", name="Admin",
        )
        school = School(
            name=f"Invite School {tag}", contact_name="Admin",
            contact_email=f"invite_admin_{tag}@t.com",
        )
        s.add_all([admin, school])
        await s.flush()
        s.add(TeacherInvite(
            school_id=school.id, email=email, invited_by=admin.id, token=token,
            status="pending", expires_at=datetime.now(UTC) + timedelta(days=7),
        ))
        await s.commit()
    return token


# ── Global integrity AI mocks ──
#
# The integrity pipeline runs as a fire-and-forget asyncio task
# spawned from submit_homework. Any test that hits the submit
# endpoint will therefore kick off a background task that calls
# Claude Vision + Sonnet unless we mock the AI helpers here.
#
# The conversational redesign has two AI surfaces to mock:
# - extract_student_work: returns a fixed extraction.
# - run_agent_turn: returns content blocks matching whatever script
#   the current test wants. Tests that care about specific agent
#   behavior override the default via `set_agent_script`.
#
# Scoped to every test via autouse so we never accidentally make
# real API calls from CI.

# Mirrors the real producer shape (INTEGRITY_EXTRACT_SCHEMA): every step
# carries problem_position (nullable), and final_answers is always present.
# Kept as an unattributed step + empty final_answers so the pipeline reads
# "work present, no final answer extracted" (no answer → no equivalence LLM
# call), matching the behavior tests were written against.
_MOCK_EXTRACTION = {
    "steps": [
        {"step_num": 1, "problem_position": None, "latex": "mock", "plain_english": "mocked extraction"},
    ],
    "final_answers": [],
    "confidence": 0.9,
}


class _TextBlock:
    """Mimics an Anthropic TextBlock (has .type + .text)."""

    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class _ToolUseBlock:
    """Mimics an Anthropic ToolUseBlock."""

    def __init__(self, name: str, tool_input: dict[str, Any], use_id: str) -> None:
        self.type = "tool_use"
        self.name = name
        self.input = tool_input
        self.id = use_id


# Mutable script the tests can swap in at runtime. Each call to
# run_agent_turn pops the next response from this list; when empty,
# returns a plain text turn so the pipeline keeps moving.
_AGENT_SCRIPT: list[list[Any]] = []
_AGENT_CALL_LOG: list[list[dict[str, Any]]] = []


def set_agent_script(script: list[list[Any]]) -> None:
    """Queue up responses for run_agent_turn. Each entry is a list of
    content blocks (_TextBlock / _ToolUseBlock) mirroring what a real
    Claude call would return."""
    _AGENT_SCRIPT.clear()
    _AGENT_SCRIPT.extend(script)


def get_agent_call_log() -> list[list[dict[str, Any]]]:
    """Return the recorded messages passed to run_agent_turn for each
    call. Tests can introspect this to assert on agent input."""
    return list(_AGENT_CALL_LOG)


def make_text(text: str) -> _TextBlock:
    return _TextBlock(text)


def make_tool_use(name: str, tool_input: dict[str, Any], use_id: str = "tool_001") -> _ToolUseBlock:
    return _ToolUseBlock(name, tool_input, use_id)


async def _mock_run_agent_turn(
    system_prompt: str,
    messages: list[dict[str, Any]],
    **kwargs: Any,
) -> list[Any]:
    _ = system_prompt
    _AGENT_CALL_LOG.append(list(messages))
    blocks: list[Any] = (
        _AGENT_SCRIPT.pop(0) if _AGENT_SCRIPT
        # Default: a benign text reply so the pipeline doesn't stall.
        else [_TextBlock("Got it — thanks!")]
    )
    # A streamed call: feed each text block's text as the model would,
    # a few characters per delta. An Exception entry in the script
    # raises after the text before it has streamed — a call that
    # fails mid-response.
    on_text = kwargs.get("on_text")
    for i, b in enumerate(blocks):
        if isinstance(b, Exception):
            raise b
        if on_text is not None and getattr(b, "type", None) == "text":
            for j in range(0, len(b.text), 4):
                await on_text(i, b.text[j:j + 4])
    return blocks


@pytest.fixture(autouse=True)
def _mock_integrity_ai() -> Any:
    """Mock every LLM call the submit pipeline fans out to.

    The submit endpoint spawns a background task that runs extraction
    (Vision) then integrity (agent) and AI grading (JSON tool). All
    three must be mocked or tests trip the real Claude client.

    `extract_student_work` is patched at its source module
    (`api.core.integrity_ai`) because school_student_practice and
    integrity_pipeline both import it by name — patching at the
    source catches both call sites in one place.
    """
    _AGENT_SCRIPT.clear()
    _AGENT_CALL_LOG.clear()
    with (
        patch(
            "api.core.integrity_ai.extract_student_work",
            new_callable=AsyncMock,
            return_value=_MOCK_EXTRACTION,
        ),
        patch(
            "api.core.integrity_pipeline.extract_student_work",
            new_callable=AsyncMock,
            return_value=_MOCK_EXTRACTION,
        ),
        patch(
            "api.core.integrity_pipeline.run_agent_turn",
            side_effect=_mock_run_agent_turn,
        ),
        # Silent per-wrong-problem diagnosis — patched at the import
        # site in integrity_pipeline so tests with multiple wrong
        # primaries don't fan out to real Claude. Tests that care
        # about specific diagnosis behavior can re-patch locally.
        patch(
            "api.core.integrity_pipeline.diagnose_wrong_problem",
            new_callable=AsyncMock,
            return_value={
                "note": "(mock diagnosis)",
                "kind": "conceptual_gap",
            },
        ),
        patch(
            "api.core.grading_ai.run_ai_grading_for_submission",
            new_callable=AsyncMock,
            return_value=None,
        ),
        # The requires-drawing classifier call (runs inside a question-text
        # save). Returning None means "no answer" — the regex value stands.
        patch(
            "api.core.drawing_requirement._llm_requires_drawing",
            new_callable=AsyncMock,
            return_value=None,
        ),
        # The method-tags classifier call (same place). None means "no
        # answer" — the keyword net's tags stand.
        patch(
            "api.core.method_requirements._llm_method_requirements",
            new_callable=AsyncMock,
            return_value=None,
        ),
        # The graph-checklist writer (scheduled when a graph question is
        # approved). An empty checklist means nothing is written.
        patch(
            "api.core.graph_checklist.write_graph_checklist",
            new_callable=AsyncMock,
            return_value=[],
        ),
        # The student's note on a graph problem, written after both parts
        # are graded (graph_feedback).
        patch(
            "api.core.graph_feedback.call_claude_json",
            new_callable=AsyncMock,
            return_value={"feedback": "(mock note)"},
        ),
        # Insights' reasons under a flagged problem, written by the
        # grading drain (reteach_reasons).
        patch(
            "api.core.reteach_reasons.call_claude_json",
            new_callable=AsyncMock,
            return_value={"reasons": []},
        ),
    ):
        yield


# Teachers in tests have confirmed their school authorized Veradic, as
# every real teacher must before a class's first student joins
# (api/core/school_authorization.py). A test of that gate asks for
# `unauthorized_teachers` to turn this off.
_AUTHORIZE_TEACHERS = {"on": True}


@event.listens_for(User, "before_insert")
def _teachers_are_authorized(_mapper: Any, _conn: Any, user: User) -> None:
    if _AUTHORIZE_TEACHERS["on"] and user.role == "teacher" and user.school_authorized_at is None:
        user.school_authorized_at = datetime.now(UTC)


@pytest.fixture
def unauthorized_teachers() -> Iterator[None]:
    _AUTHORIZE_TEACHERS["on"] = False
    try:
        yield
    finally:
        _AUTHORIZE_TEACHERS["on"] = True


@pytest.fixture(autouse=True)
def _reset_llm_shared_state() -> Iterator[None]:
    """Reset the process-global LLM state that bleeds across tests.

    Two module-level singletons in the LLM stack carry mutable state
    that survives a single test and poisons later ones — a classic
    cross-file flake that only shows up once several files run in the
    same process:

    - `llm_client._circuit` (the circuit breaker): a test that trips it
      leaves it OPEN, so the *next* file's first real Claude call is
      rejected with "Circuit breaker is open" instead of behaving
      normally. (test_session.py previously carried a local copy of
      this reset — now centralized here so every file is protected.)
    - `cost_tracker` (daily spend): accrued cost carries forward and can
      push a later test over the daily limit.

    Reset on BOTH sides of the test so neither inherited state (from a
    prior test) nor forward-leaked state (into the next) can bite.
    """
    _circuit.reset()
    cost_tracker.reset()
    yield
    _circuit.reset()
    cost_tracker.reset()


async def _drain_fire_and_forget_pools() -> None:
    """Await the fire-and-forget task pools that persist LLM telemetry.

    Beyond the integrity pipeline's own tasks, every real Claude call
    schedules an untracked background task to write its call-log /
    call-log row to the DB (see llm_logging.fire_and_forget_persist).
    Each opens its OWN session, so if
    one leaks past the test that spawned it, it can hit the DB mid-way
    through a later test — writing an LLMCall row against a user/session
    the next test just truncated, or contending on the shared Postgres.
    Drain them here so they can't cross a test boundary.
    """
    from api.core import llm_logging

    await wait_for_running(llm_logging._background_tasks)


@pytest.fixture(autouse=True)
async def _drain_integrity_tasks() -> AsyncIterator[None]:
    """Drain every background task spawned during the test.

    Runs AFTER the test body so any fire-and-forget tasks — the submit
    pipeline's extraction/integrity/diagnosis tasks AND the LLM
    telemetry persistence tasks — finish (or fail) cleanly before
    the next test starts. Prevents tasks from leaking across tests and
    hitting a session/row that's about to be truncated, or racing the
    next test on a contended local Postgres.
    """
    yield
    await drain_integrity_background_tasks()
    await drain_checklist_tasks()
    await drain_reasons_kicks()
    await _drain_fire_and_forget_pools()


async def _truncate_world_tables() -> None:
    """Wipe the tables touched by the `world` fixture so each test
    starts from a clean slate. Cheaper than dropping and recreating
    the schema."""
    async with get_session_factory()() as s:
        await s.execute(text(
            "TRUNCATE TABLE practice_activity, bank_consumption, assignment_sections, assignments, "
            "section_enrollments, sections, question_bank_items, units, courses, "
            "users RESTART IDENTITY CASCADE"
        ))
        await s.commit()


@pytest.fixture
async def world() -> dict[str, Any]:
    """Seed a school-student world: a teacher, a student, an outsider
    student (not enrolled), a course, a section, an enrollment, an
    approved primary problem with 3 approved siblings + 1 pending,
    and a published HW assignment with the primary on it.

    Used by every school-student test file.
    """
    await _truncate_world_tables()
    async with get_session_factory()() as s:
        teacher = User(
            email=f"teacher_{uuid.uuid4().hex[:6]}@t.com",
            password_hash=hash_password("x"),
            grade_level=12,
            role="teacher",
            name="T",
        )
        student = User(
            email=f"student_{uuid.uuid4().hex[:6]}@t.com",
            password_hash=hash_password("x"),
            grade_level=8,
            role="student",
            name="S",
        )
        outsider = User(
            email=f"outsider_{uuid.uuid4().hex[:6]}@t.com",
            password_hash=hash_password("x"),
            grade_level=8,
            role="student",
            name="O",
        )
        s.add_all([teacher, student, outsider])
        await s.flush()

        course = Course(name="Algebra 1", subject="math")
        s.add(course)
        await s.flush()

        # Every bank item now requires a real unit_id (Uncategorized
        # bucket removed in bd1000047). Seed a top-level unit before
        # the assignment + bank items so they can reference it.
        unit = Unit(course_id=course.id, name="Quadratics", position=0)
        s.add(unit)
        await s.flush()

        section = Section(course_id=course.id, name="Period 1")
        s.add(section)
        await s.flush()

        s.add(SectionEnrollment(
            section_id=section.id,
            course_id=course.id,
            student_id=student.id,
        ))

        # Assignment is created first so bank items can back-reference it
        # via originating_assignment_id (NOT NULL since aq1000034). The
        # content snapshot is filled in below once the primary has an id.
        assignment = Assignment(
            course_id=course.id,
            unit_ids=[unit.id],
            teacher_id=teacher.id,
            title="HW 1",
            type="homework",
            status="published",
            content={"problems": []},
        )
        s.add(assignment)
        await s.flush()

        primary = QuestionBankItem(
            course_id=course.id,
            unit_id=unit.id,
            originating_assignment_id=assignment.id,
            title="Quadratics 1",
            question="Solve x^2 - 5x + 6 = 0",
            solution_steps=[{"title": "Factor", "description": "(x-2)(x-3)"}],
            final_answer="x = 2 or x = 3",
            distractors=["x=1", "x=-2", "x=5"],
            status="approved",
            source="generated",
        )
        s.add(primary)
        await s.flush()

        siblings_approved = []
        for i, q in enumerate([
            ("Sib A", "Solve x^2 - 7x + 12 = 0", "x = 3 or x = 4"),
            ("Sib B", "Solve x^2 - 9x + 20 = 0", "x = 4 or x = 5"),
            ("Sib C", "Solve x^2 - 11x + 30 = 0", "x = 5 or x = 6"),
        ]):
            sib = QuestionBankItem(
                course_id=course.id,
                unit_id=unit.id,
                originating_assignment_id=assignment.id,
                title=q[0],
                question=q[1],
                solution_steps=[{"title": "Factor", "description": "..."}],
                final_answer=q[2],
                distractors=[f"d{i}a", f"d{i}b", f"d{i}c"],
                status="approved",
                source="practice",
                parent_question_id=primary.id,
            )
            s.add(sib)
            siblings_approved.append(sib)

        pending_sib = QuestionBankItem(
            course_id=course.id,
            unit_id=unit.id,
            originating_assignment_id=assignment.id,
            title="Sib pending",
            question="Solve x^2 - 13x + 42 = 0",
            solution_steps=[],
            final_answer="x = 6 or x = 7",
            distractors=["a", "b", "c"],
            status="pending",
            source="practice",
            parent_question_id=primary.id,
        )
        s.add(pending_sib)
        await s.flush()

        assignment.content = {"problems": [
            {
                "bank_item_id": str(primary.id), "position": 1,
                "question": primary.question,
                "solution_steps": primary.solution_steps,
                "final_answer": primary.final_answer,
                "difficulty": primary.difficulty,
            },
        ]}
        await s.flush()
        s.add(AssignmentSection(
            assignment_id=assignment.id,
            section_id=section.id,
            published_at=datetime.now(UTC),
        ))
        await s.commit()

        return {
            "student_id": student.id,
            "outsider_id": outsider.id,
            "teacher_id": teacher.id,
            "unit_id": unit.id,
            "assignment_id": assignment.id,
            "primary_id": primary.id,
            "approved_sibling_ids": [s.id for s in siblings_approved],
            "pending_sibling_id": pending_sib.id,
            "student_token": create_access_token(str(student.id), "student"),
            "outsider_token": create_access_token(str(outsider.id), "student"),
            "teacher_token": create_access_token(str(teacher.id), "teacher"),
        }
