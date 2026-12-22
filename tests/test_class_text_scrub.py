"""A deleted student's name leaves their teachers' grading text.

A class rubric, a homework's rubric notes and its answer key are written
by the teacher, can name a student ("Ava Thompson always drops the sign"),
and are sent with every later grading call in the class. When the student
is deleted, their whole name goes from that text with the same scrub the
account delete applies to stored prompts; a classmate who is still
enrolled keeps theirs.
"""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, update

from api.core.auth import create_access_token, hash_password
from api.core.class_rubric import effective_rubric
from api.core.deidentify import NAME_PLACEHOLDER
from api.core.grading_ai import _build_system_prompt
from api.database import get_session_factory
from api.models.assignment import Assignment, Submission, SubmissionGrade
from api.models.course import Course, CourseTeacher
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.user import User
from tests.conftest import auth_headers

DELETED = "Ava Thompson"
STAYS = "Noah Patel"


async def _seed(world: dict[str, Any]) -> dict[str, Any]:
    """The world's student renamed (they'll be deleted), a classmate who
    stays, and grading text naming both, with a classmate's grade frozen
    under the current rubric."""
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name=DELETED))
        classmate = User(email=f"c_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                         grade_level=8, role="student", name=STAYS)
        s.add(classmate)
        await s.flush()
        section_id = (await s.execute(select(Section.id))).scalars().first()
        course_id = (await s.execute(
            select(Assignment.course_id).where(Assignment.id == world["assignment_id"])
        )).scalar_one()
        s.add(SectionEnrollment(section_id=section_id, course_id=course_id, student_id=classmate.id))
        course_rubric = {"rules": [
            {"id": "r1", "text": f"{DELETED} may show work on the back", "points": 1},
            {"id": "r2", "text": f"{STAYS} gets extra time", "points": None},
        ], "rev": 1}
        hw_rubric = {"notes": f"Watch {DELETED.upper()}'s signs; {STAYS} uses a calculator",
                     "common_mistakes": "dropping the sign"}
        await s.execute(update(Course).where(Course.id == course_id).values(rubric=course_rubric))
        await s.execute(update(Assignment).where(Assignment.id == world["assignment_id"]).values(
            rubric=hw_rubric, answer_key={"p1": {"note": f"as {DELETED} did on the board"}, "n": 3},
        ))
        sub = Submission(assignment_id=world["assignment_id"], student_id=classmate.id, section_id=section_id)
        s.add(sub)
        await s.flush()
        grade = SubmissionGrade(submission_id=sub.id, rubric_snapshot=effective_rubric(course_rubric, hw_rubric))
        s.add(grade)
        admin = User(email=f"adm_{uuid.uuid4().hex[:6]}@t.com", password_hash=hash_password("x"),
                     grade_level=99, role="admin", name="Admin")
        s.add(admin)
        await s.commit()
        return {"course_id": course_id, "grade_id": grade.id,
                "admin_token": create_access_token(str(admin.id), "admin")}


async def _texts(world: dict[str, Any], seeded: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    async with get_session_factory()() as s:
        course_rubric = (await s.execute(
            select(Course.rubric).where(Course.id == seeded["course_id"]))).scalar_one()
        hw = (await s.execute(select(Assignment).where(Assignment.id == world["assignment_id"]))).scalar_one()
        snapshot = (await s.execute(select(SubmissionGrade.rubric_snapshot).where(
            SubmissionGrade.id == seeded["grade_id"]))).scalar_one()
        return course_rubric, hw.rubric, hw.answer_key, snapshot


async def test_deleting_a_student_takes_their_name_out_of_later_grading_prompts(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    seeded = await _seed(world)
    course_rubric, hw_rubric, _, _ = await _texts(world, seeded)
    assert DELETED in _build_system_prompt(effective_rubric(course_rubric, hw_rubric), [])

    r = await client.delete(f"/v1/admin/users/{world['student_id']}",
                            headers=auth_headers(seeded["admin_token"]))
    assert r.status_code == 200, r.text

    course_rubric, hw_rubric, answer_key, snapshot = await _texts(world, seeded)
    prompt = _build_system_prompt(effective_rubric(course_rubric, hw_rubric), [])
    stored = f"{course_rubric} {hw_rubric} {answer_key} {snapshot}"
    for text in (prompt, stored):
        assert DELETED.lower() not in text.lower()
        assert STAYS in text  # the classmate who stays is untouched
    assert f"{NAME_PLACEHOLDER} may show work on the back" in prompt
    assert hw_rubric["notes"] == f"Watch {NAME_PLACEHOLDER}'s signs; {STAYS} uses a calculator"
    assert answer_key == {"p1": {"note": f"as {NAME_PLACEHOLDER} did on the board"}, "n": 3}
    # Shape and everything else kept: rule ids, points, revision.
    assert [(r["id"], r["points"]) for r in course_rubric["rules"]] == [("r1", 1), ("r2", None)]
    assert course_rubric["rev"] == 2  # bumped: an editor opened before can't save the name back
    # The classmate's frozen rubric was scrubbed alongside, so their grade
    # doesn't read as graded under an older rubric.
    assert snapshot == effective_rubric(course_rubric, hw_rubric)


async def test_grading_text_is_untouched_while_the_student_is_enrolled(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    seeded = await _seed(world)
    before = await _texts(world, seeded)
    # Deleting someone in no class of this course changes nothing here.
    r = await client.delete(f"/v1/admin/users/{world['outsider_id']}",
                            headers=auth_headers(seeded["admin_token"]))
    assert r.status_code == 200, r.text
    assert await _texts(world, seeded) == before


async def test_a_one_word_name_leaves_the_teachers_words_alone(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """"Will" is a name and a word: the class rubric keeps both."""
    seeded = await _seed(world)
    async with get_session_factory()() as s:
        await s.execute(update(User).where(User.id == world["student_id"]).values(name="Will"))
        await s.execute(update(Course).where(Course.id == seeded["course_id"]).values(
            rubric={"rules": [{"id": "r1", "text": "Students will lose a point", "points": 1}], "rev": 2}))
        await s.commit()
    r = await client.delete(f"/v1/admin/users/{world['student_id']}",
                            headers=auth_headers(seeded["admin_token"]))
    assert r.status_code == 200, r.text
    course_rubric, *_ = await _texts(world, seeded)
    assert course_rubric == {"rules": [{"id": "r1", "text": "Students will lose a point", "points": 1}], "rev": 2}


async def test_a_copy_in_the_teachers_other_class_is_scrubbed_too(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """A homework copied to another of the teacher's classes carries its
    rubric there, where the student was never enrolled."""
    seeded = await _seed(world)
    async with get_session_factory()() as s:
        other = Course(name="Algebra 1, next year", subject="math")
        s.add(other)
        await s.flush()
        s.add(CourseTeacher(course_id=other.id, teacher_id=world["teacher_id"], role="owner"))
        s.add(CourseTeacher(course_id=seeded["course_id"], teacher_id=world["teacher_id"], role="owner"))
        unit_ids = (await s.execute(select(Assignment.unit_ids).where(
            Assignment.id == world["assignment_id"]))).scalar_one()
        copy = Assignment(course_id=other.id, unit_ids=unit_ids, teacher_id=world["teacher_id"],
                          title="HW 1", type="homework", status="draft", content={"problems": []},
                          rubric={"notes": f"Watch {DELETED}'s signs"})
        s.add(copy)
        await s.commit()
        copy_id = copy.id
    r = await client.delete(f"/v1/admin/users/{world['student_id']}",
                            headers=auth_headers(seeded["admin_token"]))
    assert r.status_code == 200, r.text
    async with get_session_factory()() as s:
        rubric = (await s.execute(select(Assignment.rubric).where(Assignment.id == copy_id))).scalar_one()
    assert rubric == {"notes": f"Watch {NAME_PLACEHOLDER}'s signs"}
