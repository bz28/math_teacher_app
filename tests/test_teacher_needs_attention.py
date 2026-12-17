"""GET /v1/teacher/needs-attention — the cross-course "Needs you today"
triage queue. One row per submission needing the teacher, prioritized
flagged → overdue → ungraded → dirty. The reason buckets must mirror the
courses-dashboard math (a row counted by to_review/flagged there must
appear here), the queue is owner-gated, and it leaks no grades — only
routing metadata.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import (
    Assignment,
    AssignmentSection,
    Submission,
    SubmissionGrade,
)
from api.models.course import Course, CourseTeacher
from api.models.integrity_check import IntegrityCheckSubmission
from api.models.section import Section
from api.models.section_enrollment import SectionEnrollment
from api.models.unit import Unit
from api.models.user import User
from tests.conftest import auth_headers as _auth


async def _seed() -> dict[str, uuid.UUID | str]:
    """A teacher + course + section + one enrolled student. Returns the
    ids tests need to attach submissions in varied states."""
    async with get_session_factory()() as s:
        teacher = User(
            email=f"teacher_{uuid.uuid4().hex[:8]}@t.com",
            password_hash=hash_password("x"),
            grade_level=12, role="teacher", name="Ms. Rivera",
        )
        student = User(
            email=f"student_{uuid.uuid4().hex[:8]}@t.com",
            password_hash=hash_password("x"),
            grade_level=8, role="student", name="Jordan Diaz",
        )
        s.add_all([teacher, student])
        await s.flush()

        course = Course(name="Algebra 1", subject="math")
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))

        unit = Unit(course_id=course.id, name="Quadratics", position=0)
        s.add(unit)
        await s.flush()

        section = Section(course_id=course.id, name="Period 3")
        s.add(section)
        await s.flush()
        s.add(SectionEnrollment(
            section_id=section.id, course_id=course.id, student_id=student.id,
        ))
        await s.commit()
        return {
            "teacher_id": teacher.id,
            "student_id": student.id,
            "course_id": course.id,
            "section_id": section.id,
            "unit_id": unit.id,
            "teacher_token": create_access_token(str(teacher.id), "teacher"),
        }


async def _publish_hw(
    w: dict[str, uuid.UUID | str],
    *,
    due_at: datetime | None,
    title: str = "HW 1",
) -> uuid.UUID:
    async with get_session_factory()() as s:
        a = Assignment(
            course_id=w["course_id"], unit_ids=[w["unit_id"]],
            teacher_id=w["teacher_id"], title=title, type="homework",
            status="published", content={"problems": []}, due_at=due_at,
        )
        s.add(a)
        await s.flush()
        s.add(AssignmentSection(
            assignment_id=a.id, section_id=w["section_id"],
            published_at=datetime.now(UTC),
        ))
        await s.commit()
        return a.id


async def _add_submission(
    w: dict[str, uuid.UUID | str],
    hw_id: uuid.UUID,
    *,
    student_id: uuid.UUID | None = None,
) -> uuid.UUID:
    async with get_session_factory()() as s:
        sub = Submission(
            assignment_id=hw_id,
            student_id=student_id or w["student_id"],
            section_id=w["section_id"], status="submitted",
        )
        s.add(sub)
        await s.flush()
        await s.commit()
        return sub.id


async def _get(w: dict[str, uuid.UUID | str], client: AsyncClient) -> dict:
    r = await client.get("/v1/teacher/needs-attention", headers=_auth(w["teacher_token"]))
    assert r.status_code == 200, r.text
    return r.json()


async def test_empty_when_nothing_pending(client: AsyncClient) -> None:
    w = await _seed()
    body = await _get(w, client)
    assert body == {"items": [], "total": 0}


async def test_ungraded_submission_surfaces(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    await _add_submission(w, hw)
    body = await _get(w, client)
    assert body["total"] == 1
    item = body["items"][0]
    assert item["reason"] == "ungraded"
    # Routing metadata is complete — the frontend builds the deep-link
    # from these, and renders who/what without a second fetch.
    assert item["student_name"] == "Jordan Diaz"
    assert item["course_name"] == "Algebra 1"
    assert item["assignment_title"] == "HW 1"
    assert item["section_name"] == "Period 3"
    assert item["course_id"] == str(w["course_id"])
    assert item["section_id"] == str(w["section_id"])
    assert item["assignment_id"] == str(hw)
    assert item["student_id"] == str(w["student_id"])
    # No grade/score field leaks.
    assert "final_score" not in item
    assert "score" not in item


async def test_overdue_ungraded_is_overdue_reason(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=datetime.now(UTC) - timedelta(days=2))
    await _add_submission(w, hw)
    body = await _get(w, client)
    assert body["items"][0]["reason"] == "overdue"


async def test_flagged_trumps_ungraded(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    sub_id = await _add_submission(w, hw)
    async with get_session_factory()() as s:
        s.add(IntegrityCheckSubmission(
            submission_id=sub_id, status="complete", disposition="flag_for_review",
        ))
        await s.commit()
    body = await _get(w, client)
    # Submission is both ungraded and flagged; flagged wins the bucket.
    assert body["total"] == 1
    assert body["items"][0]["reason"] == "flagged"


async def test_resolved_flag_drops_from_queue(client: AsyncClient) -> None:
    """A teacher who marks the integrity check reviewed clears it from
    the needs-attention queue — the flagged aggregate treats a resolved
    check as handled, no longer needing attention."""
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    sub_id = await _add_submission(w, hw)
    async with get_session_factory()() as s:
        s.add(IntegrityCheckSubmission(
            submission_id=sub_id, status="complete", disposition="flag_for_review",
        ))
        # Clean published grade so the ONLY reason this surfaces is the
        # flag — isolates the flagged aggregate from the ungraded bucket.
        s.add(SubmissionGrade(
            submission_id=sub_id, final_score=90.0, published_final_score=90.0,
            grade_published_at=datetime.now(UTC),
        ))
        await s.commit()
    # Flagged before any teacher action.
    assert (await _get(w, client))["items"][0]["reason"] == "flagged"

    # Teacher marks it reviewed (owner-gated endpoint).
    r = await client.post(
        f"/v1/teacher/integrity/submissions/{sub_id}/resolve",
        headers=_auth(w["teacher_token"]),
        json={"resolution": "cleared"},
    )
    assert r.status_code == 204, r.text

    # Resolved → flag clears, grade is clean, so it drops entirely.
    assert await _get(w, client) == {"items": [], "total": 0}


async def test_resolve_owner_gated(client: AsyncClient) -> None:
    """Only the assignment owner can resolve an integrity check — a
    different teacher is rejected and the flag stays put for the owner."""
    w1 = await _seed()
    w2 = await _seed()
    hw = await _publish_hw(w1, due_at=None)
    sub_id = await _add_submission(w1, hw)
    async with get_session_factory()() as s:
        s.add(IntegrityCheckSubmission(
            submission_id=sub_id, status="complete", disposition="flag_for_review",
        ))
        s.add(SubmissionGrade(
            submission_id=sub_id, final_score=90.0, published_final_score=90.0,
            grade_published_at=datetime.now(UTC),
        ))
        await s.commit()

    r = await client.post(
        f"/v1/teacher/integrity/submissions/{sub_id}/resolve",
        headers=_auth(w2["teacher_token"]),
        json={"resolution": "cleared"},
    )
    assert r.status_code in (403, 404), r.text
    # Still flagged for the true owner — the non-owner's call did nothing.
    assert (await _get(w1, client))["items"][0]["reason"] == "flagged"


async def test_dirty_published_grade_surfaces(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    sub_id = await _add_submission(w, hw)
    async with get_session_factory()() as s:
        s.add(SubmissionGrade(
            submission_id=sub_id, final_score=92.0, published_final_score=85.0,
            grade_published_at=datetime.now(UTC),
        ))
        await s.commit()
    body = await _get(w, client)
    assert body["items"][0]["reason"] == "dirty"


async def test_clean_published_grade_excluded(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    sub_id = await _add_submission(w, hw)
    async with get_session_factory()() as s:
        s.add(SubmissionGrade(
            submission_id=sub_id, final_score=85.0, published_final_score=85.0,
            grade_published_at=datetime.now(UTC),
        ))
        await s.commit()
    body = await _get(w, client)
    assert body == {"items": [], "total": 0}


async def test_priority_ordering(client: AsyncClient) -> None:
    """flagged → overdue → ungraded → dirty. Seed one of each on its own
    HW + student and assert the returned order matches the priority."""
    w = await _seed()
    # Extra enrolled students so each row is a distinct submission.
    async with get_session_factory()() as s:
        extra: list[uuid.UUID] = []
        for i in range(3):
            st = User(
                email=f"s{i}_{uuid.uuid4().hex[:6]}@t.com",
                password_hash=hash_password("x"), grade_level=8,
                role="student", name=f"Student {i}",
            )
            s.add(st)
            await s.flush()
            s.add(SectionEnrollment(
                section_id=w["section_id"], course_id=w["course_id"], student_id=st.id,
            ))
            extra.append(st.id)
        await s.commit()

    now = datetime.now(UTC)
    hw_flagged = await _publish_hw(w, due_at=None, title="Flagged HW")
    hw_overdue = await _publish_hw(w, due_at=now - timedelta(days=1), title="Overdue HW")
    hw_ungraded = await _publish_hw(w, due_at=now + timedelta(days=5), title="Ungraded HW")
    hw_dirty = await _publish_hw(w, due_at=None, title="Dirty HW")

    flagged_sub = await _add_submission(w, hw_flagged, student_id=w["student_id"])
    await _add_submission(w, hw_overdue, student_id=extra[0])
    await _add_submission(w, hw_ungraded, student_id=extra[1])
    dirty_sub = await _add_submission(w, hw_dirty, student_id=extra[2])

    async with get_session_factory()() as s:
        s.add(IntegrityCheckSubmission(
            submission_id=flagged_sub, status="complete", disposition="flag_for_review",
        ))
        s.add(SubmissionGrade(
            submission_id=dirty_sub, final_score=90.0, published_final_score=80.0,
            grade_published_at=now,
        ))
        await s.commit()

    body = await _get(w, client)
    reasons = [it["reason"] for it in body["items"]]
    assert reasons == ["flagged", "overdue", "ungraded", "dirty"], reasons


async def test_preview_student_excluded(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    async with get_session_factory()() as s:
        preview = User(
            email=f"preview_{uuid.uuid4().hex[:8]}@t.com",
            password_hash=hash_password("x"), grade_level=8,
            role="student", name="Preview", is_preview=True,
        )
        s.add(preview)
        await s.flush()
        s.add(SectionEnrollment(
            section_id=w["section_id"], course_id=w["course_id"], student_id=preview.id,
        ))
        s.add(Submission(
            assignment_id=hw, student_id=preview.id,
            section_id=w["section_id"], status="submitted",
        ))
        await s.commit()
    body = await _get(w, client)
    assert body == {"items": [], "total": 0}


async def test_owner_gated_other_teacher_sees_nothing(client: AsyncClient) -> None:
    w1 = await _seed()
    w2 = await _seed()
    hw = await _publish_hw(w1, due_at=None)
    await _add_submission(w1, hw)
    # w2 owns a different course — must not see w1's pending work.
    body = await _get(w2, client)
    assert body == {"items": [], "total": 0}
    # w1 does see it.
    assert (await _get(w1, client))["total"] == 1


async def test_unenrolled_after_submit_drops(client: AsyncClient) -> None:
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    await _add_submission(w, hw)
    async with get_session_factory()() as s:
        await s.execute(
            SectionEnrollment.__table__.delete().where(
                SectionEnrollment.student_id == w["student_id"],
            ),
        )
        await s.commit()
    body = await _get(w, client)
    assert body == {"items": [], "total": 0}


async def test_row_counts_match_review_page_predicates(client: AsyncClient) -> None:
    """The home queue sums these per (homework × section) into "N to
    approve", "⚑ N flagged" and "N can't be AI-graded"; each must be the
    review page's own rule for the same count, or the row a teacher
    clicks promises numbers the page she lands on doesn't show."""
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    async with get_session_factory()() as s:
        a = await s.get(Assignment, hw)
        a.ai_grading_enabled = True
        await s.commit()

    async def student() -> uuid.UUID:
        async with get_session_factory()() as s:
            u = User(
                email=f"student_{uuid.uuid4().hex[:8]}@t.com",
                password_hash=hash_password("x"), grade_level=8, role="student",
                name=f"S {uuid.uuid4().hex[:4]}",
            )
            s.add(u)
            await s.flush()
            s.add(SectionEnrollment(
                section_id=w["section_id"], course_id=w["course_id"], student_id=u.id,
            ))
            await s.commit()
            return u.id

    reading = {"steps": [], "confidence": 0.93}
    now = datetime.now(UTC)
    # Graded, not released, never approved → to approve.
    drafted = await _add_submission(w, hw)
    # Graded and approved (or hand-graded), not released → to publish only.
    approved = await _add_submission(w, hw, student_id=await student())
    # Reading flagged by the student → flagged (never AI-graded).
    misread = await _add_submission(w, hw, student_id=await student())
    # AI skipped it as unreadable → flagged AND can't be AI-graded.
    unreadable = await _add_submission(w, hw, student_id=await student())
    # Read and confirmed, waiting on the grader → none of the three.
    waiting = await _add_submission(w, hw, student_id=await student())
    async with get_session_factory()() as s:
        for sid in (drafted, approved, misread, unreadable, waiting):
            sub = await s.get(Submission, sid)
            sub.extraction = reading
            sub.submitted_at = now - timedelta(hours=2)
            sub.extraction_confirmed_at = now - timedelta(hours=1)
        (await s.get(Submission, misread)).extraction_flagged_at = now
        s.add(SubmissionGrade(submission_id=drafted, final_score=80.0, breakdown=[]))
        s.add(SubmissionGrade(
            submission_id=approved, final_score=90.0, breakdown=[], reviewed_at=now,
        ))
        s.add(SubmissionGrade(submission_id=unreadable, ai_grading_status="skipped_unreadable"))
        await s.commit()

    by_sub = {i["submission_id"]: i for i in (await _get(w, client))["items"]}
    facts = {
        k: tuple(by_sub[str(v)][f] for f in ("to_approve", "to_publish", "flagged", "cant_ai_grade"))
        for k, v in {
            "drafted": drafted, "approved": approved, "misread": misread,
            "unreadable": unreadable, "waiting": waiting,
        }.items()
    }
    assert facts == {
        "drafted": (True, False, False, False),
        "approved": (False, True, False, False),
        "misread": (False, False, True, False),
        "unreadable": (False, False, True, True),
        "waiting": (False, False, False, False),
    }


async def test_flag_kind_keeps_a_check_apart_from_a_photo_problem(client: AsyncClient) -> None:
    """Home shows "worth a look" (the understanding check) apart from a
    photo or reading problem: a blurry photo must never read as an
    integrity concern. Each kind is one branch family of `flagged_case`."""
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)

    async def student() -> uuid.UUID:
        async with get_session_factory()() as s:
            u = User(email=f"student_{uuid.uuid4().hex[:8]}@t.com", password_hash=hash_password("x"),
                     grade_level=8, role="student", name=f"S {uuid.uuid4().hex[:4]}")
            s.add(u)
            await s.flush()
            s.add(SectionEnrollment(section_id=w["section_id"], course_id=w["course_id"], student_id=u.id))
            await s.commit()
            return u.id

    asked = await _add_submission(w, hw)                                  # agent asked for review
    no_verdict = await _add_submission(w, hw, student_id=await student())  # ended without a verdict
    blurry = await _add_submission(w, hw, student_id=await student())      # check couldn't read it
    misread = await _add_submission(w, hw, student_id=await student())     # student flagged the reading
    both = await _add_submission(w, hw, student_id=await student())        # worth a look AND misread
    too_long = await _add_submission(w, hw, student_id=await student())    # grader ran out of room
    plain = await _add_submission(w, hw, student_id=await student())       # not flagged
    async with get_session_factory()() as s:
        s.add_all([
            IntegrityCheckSubmission(submission_id=asked, status="complete", disposition="flag_for_review"),
            IntegrityCheckSubmission(submission_id=no_verdict, status="complete", disposition=None),
            IntegrityCheckSubmission(submission_id=blurry, status="skipped_unreadable"),
            IntegrityCheckSubmission(submission_id=both, status="complete", disposition="flag_for_review"),
        ])
        # Too long to grade is about the grader, not the photo.
        s.add(SubmissionGrade(submission_id=too_long, ai_grading_status="skipped_too_long"))
        for sid in (misread, both):
            (await s.get(Submission, sid)).extraction_flagged_at = datetime.now(UTC)
        await s.commit()

    by_sub = {i["submission_id"]: i for i in (await _get(w, client))["items"]}
    kinds = {k: by_sub[str(v)]["flag_kind"] for k, v in {
        "asked": asked, "no_verdict": no_verdict, "blurry": blurry,
        "misread": misread, "both": both, "too_long": too_long, "plain": plain,
    }.items()}
    assert kinds == {
        "asked": "check", "no_verdict": "check", "blurry": "reading",
        "misread": "reading", "both": "check", "too_long": "too_long", "plain": None,
    }
    assert all(by_sub[str(v)]["flagged"] == (kinds[k] is not None) for k, v in {
        "asked": asked, "blurry": blurry, "plain": plain}.items())


async def test_disputed_reading_clears_once_teacher_approves_a_grade(client: AsyncClient) -> None:
    """A student-flagged reading asks one thing of the teacher: grade it
    from the photo. Once she approves that grade (reviewed_at) the flag is
    settled. It used to stay flagged forever, so a reviewed, published row
    kept the homework in "Needs you today" and "Needs your eyes · 1" on
    the review page (teacher report c5fb1569)."""
    w = await _seed()
    hw = await _publish_hw(w, due_at=None)
    sub_id = await _add_submission(w, hw)
    now = datetime.now(UTC)
    async with get_session_factory()() as s:
        (await s.get(Submission, sub_id)).extraction_flagged_at = now
        # Hand-graded but not yet approved: still flagged.
        s.add(SubmissionGrade(submission_id=sub_id, final_score=81.0))
        await s.commit()
    items = (await _get(w, client))["items"]
    assert [(i["reason"], i["flag_kind"]) for i in items] == [("flagged", "reading")]

    async with get_session_factory()() as s:
        grade = (await s.execute(
            select(SubmissionGrade).where(SubmissionGrade.submission_id == sub_id)
        )).scalar_one()
        grade.reviewed_at = now
        grade.grade_published_at = now
        grade.published_final_score = 81.0
        await s.commit()
    assert await _get(w, client) == {"items": [], "total": 0}

    # The course pills share the predicate: nothing flagged, nothing to review.
    r = await client.get("/v1/teacher/courses", headers=_auth(w["teacher_token"]))
    assert r.status_code == 200, r.text
    course = next(c for c in r.json()["courses"] if c["id"] == str(w["course_id"]))
    assert (course["flagged"], course["to_review"]) == (0, 0)
