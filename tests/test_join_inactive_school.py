"""A deactivated school's join codes stop admitting students on every path.

Signing up with a code (`/auth/register`) already refused a deactivated
school; an existing account joining with the same code (`/teacher/join`)
did not, so a student could still enter a class at a school whose
contract had ended.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.course import Course, CourseTeacher
from api.models.school import School
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User

from .conftest import auth_headers

JOIN_URL = "/v1/teacher/join"
REGISTER_URL = "/v1/auth/register"


async def _class_at_school(*, active: bool, open_: bool = True) -> dict[str, str]:
    tag = uuid.uuid4().hex[:6].upper()
    async with get_session_factory()() as s:
        school = School(name=f"School {tag}", contact_name="C", contact_email=f"c_{tag}@s.org")
        teacher = User(email=f"is_t_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=0, role="teacher", name="T")
        student = User(email=f"is_s_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=9, role="student", name="S")
        s.add_all([school, teacher, student])
        await s.flush()
        course = Course(name=f"Algebra {tag}", subject="math", school_id=school.id)
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        section = Section(course_id=course.id, name="Period 1", join_code=f"IS{tag}", enrollment_open=open_)
        s.add(section)
        await s.flush()
        await s.execute(update(School).where(School.id == school.id).values(is_active=active))
        await s.commit()
        return {
            "tag": tag,
            "code": f"IS{tag}",
            "student_id": str(student.id),
            "student_email": student.email,
            "course_id": str(course.id),
            "section_id": str(section.id),
            "teacher_token": create_access_token(str(teacher.id), "teacher"),
            "student_token": create_access_token(str(student.id), "student"),
        }


async def _enrollments(student_id: str) -> int:
    async with get_session_factory()() as s:
        return len((await s.execute(
            select(SectionEnrollment.id).where(SectionEnrollment.student_id == uuid.UUID(student_id))
        )).all())


async def test_existing_student_cant_join_a_deactivated_schools_class(client: AsyncClient) -> None:
    fx = await _class_at_school(active=False)
    r = await client.post(JOIN_URL, headers=auth_headers(fx["student_token"]), json={"join_code": fx["code"]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."
    assert await _enrollments(fx["student_id"]) == 0


async def test_existing_student_joins_an_active_schools_class(client: AsyncClient) -> None:
    fx = await _class_at_school(active=True)
    r = await client.post(JOIN_URL, headers=auth_headers(fx["student_token"]), json={"join_code": fx["code"]})
    assert r.status_code == 200, r.text
    assert await _enrollments(fx["student_id"]) == 1


async def test_signup_with_a_deactivated_schools_code_is_still_refused(client: AsyncClient) -> None:
    fx = await _class_at_school(active=False)
    r = await client.post(REGISTER_URL, json={
        "email": f"is_signup_{fx['tag'].lower()}@t.com", "password": "StrongPass1",
        "name": "New", "grade_level": 9, "join_code": fx["code"],
    })
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."


async def test_teacher_cant_add_an_existing_student_to_a_deactivated_schools_class(client: AsyncClient) -> None:
    """The teacher's add-by-email enrolls an existing account directly, so it
    must hold the same rule."""
    fx = await _class_at_school(active=False)
    r = await client.post(
        f"/v1/teacher/courses/{fx['course_id']}/sections/{fx['section_id']}/invites",
        headers=auth_headers(fx["teacher_token"]), json={"email": fx["student_email"]},
    )
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."
    assert await _enrollments(fx["student_id"]) == 0


async def test_a_closed_class_at_a_deactivated_school_says_the_school_is_gone(client: AsyncClient) -> None:
    """"Ask your teacher to reopen it" can't help when the school is gone."""
    fx = await _class_at_school(active=False, open_=False)
    r = await client.post(JOIN_URL, headers=auth_headers(fx["student_token"]), json={"join_code": fx["code"]})
    assert r.status_code == 403
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."
    r = await client.post(REGISTER_URL, json={
        "email": f"is_closed_{fx['tag'].lower()}@t.com", "password": "StrongPass1",
        "name": "New", "grade_level": 9, "join_code": fx["code"],
    })
    assert r.status_code == 400
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."


async def test_teacher_cant_invite_a_new_email_or_resend_at_a_deactivated_school(client: AsyncClient) -> None:
    """No invite email goes out whose link would be refused at claim."""
    fx = await _class_at_school(active=True)
    url = f"/v1/teacher/courses/{fx['course_id']}/sections/{fx['section_id']}/invites"
    headers = auth_headers(fx["teacher_token"])
    r = await client.post(url, headers=headers, json={"email": f"new_{fx['tag'].lower()}@t.com"})
    assert r.status_code == 200, r.text
    invite_id = r.json()["invite"]["id"]
    async with get_session_factory()() as s:
        await s.execute(update(School).where(School.name == f"School {fx['tag']}").values(is_active=False))
        await s.commit()
    r = await client.post(url, headers=headers, json={"email": f"new2_{fx['tag'].lower()}@t.com"})
    assert r.status_code == 403, r.text
    r = await client.post(f"{url}/{invite_id}/resend", headers=auth_headers(fx["teacher_token"]))
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "This class's school is no longer active on Veradic."
