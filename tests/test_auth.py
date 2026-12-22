import pytest
from httpx import AsyncClient

from .conftest import make_join_code, make_teacher_invite

REGISTER_URL = "/v1/auth/register"
LOGIN_URL = "/v1/auth/login"
REFRESH_URL = "/v1/auth/refresh"
ME_URL = "/v1/auth/me"


async def _user(email: str = "test@example.com", password: str = "StrongPass1", grade_level: int = 8) -> dict:
    """A student signup payload with a fresh class join code (signup is invite-only)."""
    return {
        "email": email, "password": password, "name": "Test",
        "grade_level": grade_level, "join_code": await make_join_code(),
    }


@pytest.mark.asyncio
async def test_register_success(client: AsyncClient) -> None:
    resp = await client.post(REGISTER_URL, json=await _user("reg@test.com"))
    assert resp.status_code == 201
    data = resp.json()
    assert "access_token" in data
    assert "refresh_token" in data


@pytest.mark.asyncio
async def test_register_duplicate_email(client: AsyncClient) -> None:
    await client.post(REGISTER_URL, json=await _user("dup@test.com"))
    resp = await client.post(REGISTER_URL, json=await _user("dup@test.com"))
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_register_weak_password(client: AsyncClient) -> None:
    resp = await client.post(REGISTER_URL, json=await _user("weak@test.com", password="short"))
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_register_invalid_grade(client: AsyncClient) -> None:
    resp = await client.post(REGISTER_URL, json=await _user("grade@test.com", grade_level=99))
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_login_success(client: AsyncClient) -> None:
    await client.post(REGISTER_URL, json=await _user("login@test.com"))
    resp = await client.post(LOGIN_URL, json={"email": "login@test.com", "password": "StrongPass1"})
    assert resp.status_code == 200
    assert "access_token" in resp.json()


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient) -> None:
    await client.post(REGISTER_URL, json=await _user("wrongpw@test.com"))
    resp = await client.post(LOGIN_URL, json={"email": "wrongpw@test.com", "password": "WrongPass1"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_nonexistent_user(client: AsyncClient) -> None:
    resp = await client.post(LOGIN_URL, json={"email": "noone@test.com", "password": "StrongPass1"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_refresh_token_rotation(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("refresh@test.com"))
    refresh_token = reg.json()["refresh_token"]

    # Use refresh token
    resp = await client.post(REFRESH_URL, json={"refresh_token": refresh_token})
    assert resp.status_code == 200
    new_tokens = resp.json()
    assert "access_token" in new_tokens
    assert new_tokens["refresh_token"] != refresh_token

    # Old refresh token should be rejected
    resp2 = await client.post(REFRESH_URL, json={"refresh_token": refresh_token})
    assert resp2.status_code == 401


@pytest.mark.asyncio
async def test_refresh_reuse_invalidates_family(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("family@test.com"))
    old_refresh = reg.json()["refresh_token"]

    # Rotate once
    resp = await client.post(REFRESH_URL, json={"refresh_token": old_refresh})
    new_refresh = resp.json()["refresh_token"]

    # Reuse old token (theft detection) — should invalidate family
    await client.post(REFRESH_URL, json={"refresh_token": old_refresh})

    # New token should also be invalidated now
    resp3 = await client.post(REFRESH_URL, json={"refresh_token": new_refresh})
    assert resp3.status_code == 401


@pytest.mark.asyncio
async def test_me_with_valid_token(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("me@test.com"))
    token = reg.json()["access_token"]
    resp = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["email"] == "me@test.com"
    assert resp.json()["name"] == "Test"
    assert resp.json()["grade_level"] == 8


@pytest.mark.asyncio
async def test_me_without_token(client: AsyncClient) -> None:
    resp = await client.get(ME_URL)
    assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_me_with_invalid_token(client: AsyncClient) -> None:
    resp = await client.get(ME_URL, headers={"Authorization": "Bearer invalid.token.here"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_pending_token_cannot_authenticate(client: AsyncClient) -> None:
    """The mfa_pending token proves only the password step — it must NOT
    authenticate normal endpoints, or it would defeat the second factor and
    expose the personal-data export at /auth/my-data."""
    from api.core.auth import decode_access_token
    from api.core.mfa import create_pending_token

    reg = await client.post(REGISTER_URL, json=await _user("pending@test.com"))
    payload = decode_access_token(reg.json()["access_token"])
    assert payload is not None  # a real access token still decodes
    pending = create_pending_token(str(payload["sub"]))
    for url in (ME_URL, "/v1/auth/my-data"):
        resp = await client.get(url, headers={"Authorization": f"Bearer {pending}"})
        assert resp.status_code == 401, f"{url} accepted the mfa_pending token"


# ── Teacher self-signup ──────────────────────────────────────────────


async def _user_exists(email: str) -> bool:
    from sqlalchemy import select

    from api.database import get_session_factory
    from api.models.user import User

    async with get_session_factory()() as session:
        return (await session.execute(
            select(User.id).where(User.email == email)
        )).scalar_one_or_none() is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("grade_level", [8, 12])
async def test_student_signup_without_join_code_is_refused(
    client: AsyncClient, grade_level: int,
) -> None:
    """Invite-only: a student with no join code or class invite gets a 400
    and no account. The grade-12 case is the Nov 9 prod signup: a solo
    student who then spent LLM calls on the self-study tools."""
    email = f"solo_student_{grade_level}@test.com"
    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Solo",
        "grade_level": grade_level, "role": "student",
    })
    assert resp.status_code == 400, resp.text
    assert "join code" in resp.json()["detail"]
    assert not await _user_exists(email)


@pytest.mark.asyncio
async def test_whitespace_join_code_is_not_a_code(client: AsyncClient) -> None:
    """A blank-looking code must not get past the invite-only gate. If it
    did, the request would reach the duplicate-email check and answer 409
    for a registered email, telling a code-less caller who has an account."""
    email = "blank_code@test.com"
    first = await client.post(REGISTER_URL, json=await _user(email))
    assert first.status_code == 201, first.text

    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Blank",
        "grade_level": 12, "join_code": "   ",
    })
    assert resp.status_code == 400, resp.text
    assert "To create a student account" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_join_code_from_deactivated_school_is_refused(client: AsyncClient) -> None:
    """Join codes are now the main way in, so they follow the class-invite
    rule: a deactivated school's codes stop admitting students."""
    import uuid

    from api.database import get_session_factory
    from api.models.course import Course
    from api.models.school import School
    from api.models.section import Section

    tag = uuid.uuid4().hex[:6].upper()
    async with get_session_factory()() as s:
        school = School(
            name=f"Closed School {tag}", contact_name="x",
            contact_email=f"closed_{tag.lower()}@t.com", is_active=False,
        )
        s.add(school)
        await s.flush()
        course = Course(name=f"Algebra {tag}", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(Section(course_id=course.id, name="Period 1", join_code=f"CL{tag}"))
        await s.commit()

    email = f"closed_school_student_{tag.lower()}@test.com"
    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Late",
        "grade_level": 9, "join_code": f"CL{tag}",
    })
    assert resp.status_code == 400, resp.text
    assert "no longer active" in resp.json()["detail"]
    assert not await _user_exists(email)


@pytest.mark.asyncio
async def test_teacher_signup_without_invite_is_refused(client: AsyncClient) -> None:
    """Teachers come in through a school invite after a demo. A bare
    role=teacher signup used to mint a personal 'individual' school; now
    it gets a 400 pointing at the demo page, and creates nothing."""
    from sqlalchemy import func, select

    from api.database import get_session_factory
    from api.models.school import School

    async with get_session_factory()() as session:
        schools_before = (await session.execute(select(func.count(School.id)))).scalar_one()

    resp = await client.post(REGISTER_URL, json={
        "email": "solo_teacher@test.com", "password": "StrongPass1",
        "name": "Solo Teacher", "grade_level": 12, "role": "teacher",
    })
    assert resp.status_code == 400, resp.text
    assert "demo" in resp.json()["detail"]
    assert not await _user_exists("solo_teacher@test.com")

    async with get_session_factory()() as session:
        schools_after = (await session.execute(select(func.count(School.id)))).scalar_one()
    assert schools_after == schools_before


@pytest.mark.asyncio
async def test_teacher_signup_with_invite_joins_the_school(client: AsyncClient) -> None:
    """The path that stays open for teachers: the invite from their school."""
    from sqlalchemy import select

    from api.database import get_session_factory
    from api.models.teacher_invite import TeacherInvite

    email = "invited_teacher@test.com"
    token = await make_teacher_invite(email)
    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Invited Teacher",
        "grade_level": 12, "role": "teacher", "invite_token": token,
    })
    assert resp.status_code == 201, resp.text

    me = await client.get(ME_URL, headers={"Authorization": f"Bearer {resp.json()['access_token']}"})
    assert me.json()["role"] == "teacher"
    async with get_session_factory()() as session:
        invite = (await session.execute(
            select(TeacherInvite).where(TeacherInvite.token == token)
        )).scalar_one()
    assert me.json()["school_id"] == str(invite.school_id)
    assert invite.status == "accepted"


@pytest.mark.asyncio
async def test_under_13_student_can_join_with_a_join_code(client: AsyncClient) -> None:
    """Younger students join under the school-consent exception, so a join
    code admits them; the old under-13 self-signup gate is now covered by
    the invite-only rule."""
    resp = await client.post(REGISTER_URL, json=await _user("sixth_grader@test.com", grade_level=6))
    assert resp.status_code == 201, resp.text


@pytest.mark.asyncio
async def test_join_code_with_teacher_role_forces_student(client: AsyncClient) -> None:
    """role=teacher + a valid join_code must resolve to a student account.

    Regression: the join_code branch needs its own role-override or a
    caller could use a leaked code to escalate into a teacher attached
    to that school.
    """
    import uuid

    from sqlalchemy import select

    from api.database import get_session_factory
    from api.models.course import Course
    from api.models.section import Section
    from api.models.user import User

    tag = uuid.uuid4().hex[:6].upper()
    async with get_session_factory()() as s:
        course = Course(name=f"Algebra {tag}", subject="math")
        s.add(course)
        await s.flush()
        section = Section(
            course_id=course.id,
            name="Period 1",
            join_code=f"JC{tag}",
        )
        s.add(section)
        await s.commit()

    payload = {
        "email": f"escalate_{tag.lower()}@test.com",
        "password": "StrongPass1",
        "name": "Escalator",
        "grade_level": 8,
        "role": "teacher",
        "join_code": f"JC{tag}",
    }
    resp = await client.post(REGISTER_URL, json=payload)
    assert resp.status_code == 201, resp.text

    async with get_session_factory()() as s:
        user = (await s.execute(
            select(User).where(User.email == payload["email"])
        )).scalar_one()
        assert user.role == "student", "join_code must force student role"


@pytest.mark.asyncio
async def test_indie_teacher_join_code_stamps_student_with_individual_school(
    client: AsyncClient,
) -> None:
    """An indie teacher (one of the pre-beta self-signups) has a course +
    section + join code; a student joining via that
    code must get the same school_id as the teacher (the synthetic
    'individual' school). Without this, the student lands on the
    consumer homepage instead of /school/student.
    """
    import uuid

    from sqlalchemy import select

    from api.core.auth import hash_password
    from api.database import get_session_factory
    from api.models.course import Course, CourseTeacher
    from api.models.school import SCHOOL_KIND_INDIVIDUAL, School
    from api.models.section import Section
    from api.models.user import User

    tag = uuid.uuid4().hex[:6].lower()

    # Indie teachers can no longer sign up, but the ones who did keep
    # their 'individual' school and still run classes, so seed one directly.
    teacher_school_id = None
    async with get_session_factory()() as s:
        school = School(
            name=f"Indie Teacher {tag}'s classroom", kind=SCHOOL_KIND_INDIVIDUAL,
            contact_name="Indie Teacher", contact_email=f"indie_{tag}@t.com",
        )
        s.add(school)
        await s.flush()
        teacher = User(
            email=f"indie_{tag}@t.com", password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Indie Teacher", school_id=school.id,
        )
        s.add(teacher)
        await s.flush()
        teacher_school_id = school.id

        course = Course(
            name=f"Indie Course {tag}",
            subject="math",
            school_id=teacher_school_id,
        )
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(
            course_id=course.id, teacher_id=teacher.id, role="owner",
        ))
        section = Section(
            course_id=course.id,
            name="Period 1",
            join_code=f"IND{tag.upper()}",
        )
        s.add(section)
        await s.commit()

    student_payload = {
        "email": f"indie_student_{tag}@t.com",
        "password": "StrongPass1",
        "name": "Student",
        "grade_level": 8,
        "role": "student",
        "join_code": f"IND{tag.upper()}",
    }
    resp = await client.post(REGISTER_URL, json=student_payload)
    assert resp.status_code == 201, resp.text

    async with get_session_factory()() as s:
        student = (await s.execute(
            select(User).where(User.email == student_payload["email"])
        )).scalar_one()
        # Same school as the indie teacher — the fix.
        assert student.school_id == teacher_school_id

        school = (await s.execute(
            select(School).where(School.id == student.school_id)
        )).scalar_one()
        assert school.kind == SCHOOL_KIND_INDIVIDUAL


TOUR_SEEN_URL = "/v1/auth/me/tour-seen"


@pytest.mark.asyncio
async def test_tours_seen_defaults_empty(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("tour_default@test.com"))
    token = reg.json()["access_token"]
    resp = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["tours_seen"] == []


@pytest.mark.asyncio
async def test_mark_tour_seen_records_and_is_idempotent(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("tour_mark@test.com"))
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post(TOUR_SEEN_URL, json={"persona": "teacher"}, headers=headers)
    assert resp.status_code == 204

    me = await client.get(ME_URL, headers=headers)
    assert me.json()["tours_seen"] == ["teacher"]

    # Idempotent — re-marking the same persona doesn't duplicate or error.
    resp2 = await client.post(TOUR_SEEN_URL, json={"persona": "teacher"}, headers=headers)
    assert resp2.status_code == 204
    me2 = await client.get(ME_URL, headers=headers)
    assert me2.json()["tours_seen"] == ["teacher"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "persona",
    [
        "teacher",
        "student",
        "personal",
    ],
)
async def test_mark_tour_seen_accepts_every_persona(
    client: AsyncClient, persona: str
) -> None:
    # Every onboarding key must be markable so each tour stays once-only:
    # the three persona overviews (teacher, school student, personal
    # learner). The teacher overview now walks every workspace tab, so
    # the old per-feature walkthrough keys were retired.
    reg = await client.post(REGISTER_URL, json=await _user(f"tour_{persona}@test.com"))
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post(TOUR_SEEN_URL, json={"persona": persona}, headers=headers)
    assert resp.status_code == 204

    me = await client.get(ME_URL, headers=headers)
    assert me.json()["tours_seen"] == [persona]


@pytest.mark.asyncio
async def test_mark_tour_seen_rejects_unknown_persona(client: AsyncClient) -> None:
    reg = await client.post(REGISTER_URL, json=await _user("tour_bad@test.com"))
    token = reg.json()["access_token"]
    resp = await client.post(
        TOUR_SEEN_URL, json={"persona": "astronaut"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_mark_tour_seen_requires_auth(client: AsyncClient) -> None:
    resp = await client.post(TOUR_SEEN_URL, json={"persona": "teacher"})
    assert resp.status_code == 401


# ── Brute-force lockout ───────────────────────────────────────────────────

SET_PASSWORD_URL = "/v1/auth/set-password"


async def _lock_out(client: AsyncClient, email: str) -> None:
    await client.post(REGISTER_URL, json=await _user(email))
    for _ in range(5):
        await client.post(LOGIN_URL, json={"email": email, "password": "WrongPass1"})
    resp = await client.post(LOGIN_URL, json={"email": email, "password": "StrongPass1"})
    assert resp.status_code == 429


async def _set_user(email: str, **fields: object) -> None:
    from sqlalchemy import update

    from api.database import get_session_factory
    from api.models.user import User

    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.email == email).values(**fields))
        await s.commit()


@pytest.mark.asyncio
async def test_password_reset_clears_lockout(client: AsyncClient) -> None:
    import hashlib

    email = "lockreset@test.com"
    await _lock_out(client, email)
    await _set_user(email, password_reset_token_hash=hashlib.sha256(b"reset-tok").hexdigest())

    resp = await client.post(SET_PASSWORD_URL, json={"token": "reset-tok", "password": "NewStrong1"})
    assert resp.status_code == 200
    resp = await client.post(LOGIN_URL, json={"email": email, "password": "NewStrong1"})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_expired_lockout_restarts_failure_count(client: AsyncClient) -> None:
    from datetime import UTC, datetime, timedelta

    email = "lockexpire@test.com"
    await _lock_out(client, email)
    await _set_user(email, locked_until=datetime.now(UTC) - timedelta(seconds=1))

    # One typo after the lock runs out must not re-lock the account.
    resp = await client.post(LOGIN_URL, json={"email": email, "password": "WrongPass1"})
    assert resp.status_code == 401
    resp = await client.post(LOGIN_URL, json={"email": email, "password": "StrongPass1"})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_made_up_join_code_does_not_reveal_a_registered_email(client: AsyncClient) -> None:
    """A wrong code must be refused before the duplicate-email check, or any
    caller could ask whether an email has an account by sending a made-up
    code with it."""
    email = "taken_bad_code@test.com"
    first = await client.post(REGISTER_URL, json=await _user(email))
    assert first.status_code == 201, first.text

    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Probe",
        "grade_level": 12, "join_code": "ZZZZZZ",
    })
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Invalid join code"


@pytest.mark.asyncio
async def test_made_up_teacher_invite_does_not_reveal_a_registered_email(client: AsyncClient) -> None:
    email = "taken_bad_invite@test.com"
    first = await client.post(REGISTER_URL, json=await _user(email))
    assert first.status_code == 201, first.text

    resp = await client.post(REGISTER_URL, json={
        "email": email, "password": "StrongPass1", "name": "Probe",
        "role": "teacher", "invite_token": "not-a-real-invite",
    })
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Invalid or expired invite"
