"""Teacher "Report a problem" — POST /v1/teacher/reports and the admin
list/detail/resolve endpoints under /v1/admin/reports.

Covers: a submission-scoped report snapshots names/titles/problem text
server-side; a teacher can't file a report against someone else's
submission (IDOR → 404); a context-free sidebar report stores no
pointers; unknown kinds are rejected; admins can list open/resolved,
resolve with a note, and reopen.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from api.core.auth import create_access_token, hash_password
from api.database import get_session_factory
from api.models.assignment import Assignment, AssignmentSection, Submission
from api.models.course import Course, CourseTeacher
from api.models.question_bank import QuestionBankItem
from api.models.section import Section
from api.models.unit import Unit
from api.models.user import User
from tests.conftest import auth_headers


@pytest.fixture
async def world() -> dict[str, Any]:
    tag = uuid.uuid4().hex[:6]
    async with get_session_factory()() as s:
        await s.execute(text("DELETE FROM teacher_reports"))
        teacher = User(email=f"rep_t_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=12, role="teacher", name="Ms. Okafor")
        other = User(email=f"rep_o_{tag}@t.com", password_hash=hash_password("x"),
                     grade_level=12, role="teacher", name="Other")
        student = User(email=f"rep_s_{tag}@t.com", password_hash=hash_password("x"),
                       grade_level=9, role="student", name="D. Park")
        admin = User(email=f"rep_a_{tag}@t.com", password_hash=hash_password("x"),
                     grade_level=12, role="admin", name="Admin")
        s.add_all([teacher, other, student, admin])
        await s.flush()
        course = Course(name="Algebra 1", subject="math")
        s.add(course)
        await s.flush()
        s.add(CourseTeacher(course_id=course.id, teacher_id=teacher.id, role="owner"))
        section = Section(course_id=course.id, name="Period 3")
        unit = Unit(course_id=course.id, name="Systems", position=0)
        s.add_all([section, unit])
        await s.flush()
        assignment = Assignment(
            course_id=course.id, teacher_id=teacher.id, title="Solving Systems", type="homework",
            status="published", content={"problem_ids": []}, unit_ids=[unit.id],
        )
        practice = Assignment(
            course_id=course.id, teacher_id=teacher.id, title="Parallel Lines", type="practice",
            status="draft", content={"problem_ids": []}, unit_ids=[unit.id],
        )
        s.add_all([assignment, practice])
        await s.flush()
        item = QuestionBankItem(
            course_id=course.id, unit_id=unit.id, created_by_id=teacher.id,
            originating_assignment_id=assignment.id,
            title="Graphing", question="Solve the system by graphing.", solution_steps=[],
            final_answer="(2, 3)", difficulty="medium", status="approved", format="frq",
        )
        s.add(item)
        await s.flush()
        assignment.content = {"problem_ids": [str(item.id)]}
        s.add(AssignmentSection(assignment_id=assignment.id, section_id=section.id,
                                published_at=datetime.now(UTC)))
        sub = Submission(assignment_id=assignment.id, student_id=student.id,
                         section_id=section.id, status="submitted", files=[])
        s.add(sub)
        await s.commit()
        return {
            "teacher": create_access_token(str(teacher.id), "teacher"),
            "other": create_access_token(str(other.id), "teacher"),
            "admin": create_access_token(str(admin.id), "admin"),
            "submission_id": str(sub.id),
            "problem_id": str(item.id),
            "course_id": str(course.id),
            "assignment_id": str(assignment.id),
            "practice_id": str(practice.id),
            "section_id": str(section.id),
        }


def _payload(w: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "wrong_grade",
        "note": "  Student only drew one line but got full credit.  ",
        "page_url": "https://veradicai.com/school/teacher/x",
        "submission_id": w["submission_id"],
        "problem_id": w["problem_id"],
        "problem_position": 4,
        "ai_grade": {"score_status": "full", "percent": 100, "confidence": 0.95, "reasoning": "matches key"},
        "teacher_grade": {"score_status": "partial", "percent": 50},
    }


async def test_submission_report_snapshots_context(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]), json=_payload(world))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]

    d = await client.get(f"/v1/admin/reports/{rid}", headers=auth_headers(world["admin"]))
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["status"] == "open"
    assert body["kind"] == "wrong_grade"
    assert body["note"] == "Student only drew one line but got full credit."
    assert body["teacher_name"] == "Ms. Okafor"
    assert body["student_name"] == "D. Park"
    assert body["assignment_title"] == "Solving Systems"
    assert body["course_name"] == "Algebra 1"
    assert body["problem_question"] == "Solve the system by graphing."
    assert body["problem_position"] == 4
    assert body["ai_grade"]["percent"] == 100
    assert body["teacher_grade"]["percent"] == 50


async def test_other_teacher_cannot_report_my_submission(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["other"]), json=_payload(world))
    assert r.status_code == 404, r.text


async def test_context_free_report_stores_no_pointers(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.post(
        "/v1/teacher/reports", headers=auth_headers(world["teacher"]),
        json={"kind": "broken", "note": "Roster page spins forever", "page_url": "https://x/y"},
    )
    assert r.status_code == 201, r.text
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["submission_id"] is None and d["student_name"] is None and d["ai_grade"] is None
    assert d["page_url"] == "https://x/y"


async def test_unknown_kind_rejected(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                          json={"kind": "lol"})
    assert r.status_code == 422


async def test_admin_list_resolve_reopen(client: AsyncClient, world: dict[str, Any]) -> None:
    h_t, h_a = auth_headers(world["teacher"]), auth_headers(world["admin"])
    rid = (await client.post("/v1/teacher/reports", headers=h_t, json=_payload(world))).json()["id"]
    (await client.post("/v1/teacher/reports", headers=h_t, json={"kind": "other"})).raise_for_status()

    lst = (await client.get("/v1/admin/reports", headers=h_a)).json()
    assert lst["counts"] == {"open": 2, "resolved": 0}
    assert [x["id"] for x in lst["reports"]][-1] == rid  # newest first → ours is oldest

    p = await client.patch(f"/v1/admin/reports/{rid}", headers=h_a,
                           json={"status": "resolved", "resolution_note": "Fixed in #912"})
    assert p.status_code == 200, p.text
    assert p.json()["status"] == "resolved" and p.json()["resolved_at"] is not None
    assert p.json()["resolution_note"] == "Fixed in #912"

    lst = (await client.get("/v1/admin/reports?status=open", headers=h_a)).json()
    assert lst["counts"] == {"open": 1, "resolved": 1}
    assert all(x["id"] != rid for x in lst["reports"])
    assert len((await client.get("/v1/admin/reports?status=all", headers=h_a)).json()["reports"]) == 2

    p = await client.patch(f"/v1/admin/reports/{rid}", headers=h_a, json={"status": "open"})
    assert p.json()["status"] == "open" and p.json()["resolved_at"] is None

    # Teachers can't read the admin list.
    assert (await client.get("/v1/admin/reports", headers=h_t)).status_code == 403


async def test_foreign_problem_id_is_dropped(client: AsyncClient, world: dict[str, Any]) -> None:
    """A bank item that isn't on the submission's assignment can't have
    its text laundered into the report's snapshot."""
    payload = {**_payload(world), "problem_id": str(uuid.uuid4())}
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]), json=payload)
    assert r.status_code == 201, r.text
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["problem_id"] is None and d["problem_question"] is None
    assert d["problem_position"] == 4  # the teacher's own position label still stands


async def test_page_url_must_be_http(client: AsyncClient, world: dict[str, Any]) -> None:
    r = await client.post(
        "/v1/teacher/reports", headers=auth_headers(world["teacher"]),
        json={"kind": "broken", "page_url": "javascript:alert(1)"},
    )
    assert r.status_code == 422


async def test_grade_numbers_are_bounded(client: AsyncClient, world: dict[str, Any]) -> None:
    # httpx's json= refuses inf itself, so send the raw body the way a
    # hand-crafted client would.
    body = {
        **_payload(world),
        "ai_grade": {"score_status": "full", "percent": 250, "confidence": 2, "reasoning": ""},
    }
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]), json=body)
    assert r.status_code == 422
    # Python's json parser accepts a bare `Infinity`; allow_inf_nan=False
    # rejects it at validation. (FastAPI then tries to echo `inf` in the
    # 422 body and trips its own JSON encoder — a framework quirk on any
    # float field, so assert on the outcome that matters: rejected,
    # nothing stored.)
    raw = '{"kind": "wrong_grade", "ai_grade": {"score_status": "full", "percent": Infinity, "reasoning": ""}}'
    r = await client.post(
        "/v1/teacher/reports", headers={**auth_headers(world["teacher"]), "content-type": "application/json"},
        content=raw,
    )
    assert r.status_code in (422, 500)
    lst = (await client.get("/v1/admin/reports?status=all", headers=auth_headers(world["admin"]))).json()
    assert lst["reports"] == []


async def test_email_carries_only_the_kind_and_links(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from api.routes import teacher_reports as mod

    sent: list[dict[str, Any]] = []

    async def fake_send(*, to: list[str], subject: str, html: str) -> None:
        sent.append({"to": to, "subject": subject, "html": html})

    monkeypatch.setattr(mod, "send_email", fake_send)
    monkeypatch.setattr(mod.settings, "admin_alert_emails", ["founder@t.com"])
    payload = {**_payload(world), "note": "<img src=x onerror=alert(1)> one line only"}
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]), json=payload)
    assert r.status_code == 201, r.text
    await asyncio.sleep(0)  # let the notify task run
    assert len(sent) == 1
    m = sent[0]
    assert m["to"] == ["founder@t.com"]
    assert m["subject"] == "[Report] Grade or reasoning is wrong"
    # No note, grades, AI reasoning, problem or names: those stay in the
    # admin console, which needs a sign-in.
    for kept_out in ("img src", "one line only", "Ms. Okafor", "D. Park", "100%", "50%",
                     "matches key", "Solving Systems", "@t.com"):
        assert kept_out not in m["html"], kept_out
    assert "/reports/" in m["html"]
    # The primary link lands on the student's work at the reported
    # problem; the report page stays beside it. Ids only in the URLs.
    rid = r.json()["id"]
    trace = f"https://admin.veradicai.com/submissions/{world['submission_id']}/trace#p4"
    assert f'href="{trace}"' in m["html"]
    assert "Open submission at Problem 4" in m["html"]
    assert f'href="https://admin.veradicai.com/reports/{rid}"' in m["html"]
    assert m["html"].index(trace) < m["html"].index(f"/reports/{rid}")


async def _capture_email(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any],
) -> tuple[str, str]:
    import asyncio

    from api.routes import teacher_reports as mod

    sent: list[str] = []

    async def fake_send(*, to: list[str], subject: str, html: str) -> None:
        sent.append(html)

    monkeypatch.setattr(mod, "send_email", fake_send)
    monkeypatch.setattr(mod.settings, "admin_alert_emails", ["founder@t.com"])
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]), json=payload)
    assert r.status_code == 201, r.text
    await asyncio.sleep(0)
    assert len(sent) == 1
    return r.json()["id"], sent[0]


async def test_email_whole_submission_links_trace_without_anchor(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {**_payload(world), "problem_id": None, "problem_position": None}
    _, html = await _capture_email(client, world, monkeypatch, payload)
    assert f'href="https://admin.veradicai.com/submissions/{world["submission_id"]}/trace"' in html
    assert ">Open submission<" in html
    assert "#p" not in html


async def test_email_context_free_report_links_only_the_report(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {"kind": "broken", "note": "Page froze", "page_url": "https://veradicai.com/school/teacher"}
    rid, html = await _capture_email(client, world, monkeypatch, payload)
    assert "/submissions/" not in html
    assert f'href="https://admin.veradicai.com/reports/{rid}"' in html
    assert "Open in admin console" in html
    assert "Page froze" not in html and "veradicai.com/school" not in html


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/school/teacher/courses/{c}", "Class page · Algebra 1"),
        ("/school/teacher/courses/{c}?tab=submissions", "Class page · Algebra 1 · Submissions"),
        ("/school/teacher/courses/{c}/homework/{h}", "Homework · Solving Systems"),
        ("/school/teacher/courses/{c}/homework/{h}/sections/{s}/review?student=x",
         "Homework review · Solving Systems · Period 3"),
        # Practice sets live on the homework routes; the console says practice.
        ("/school/teacher/courses/{c}/homework/{p}/review", "Practice review · Parallel Lines"),
        ("/school/teacher/courses/{c}/homework/{p}", "Practice · Parallel Lines"),
        ("/school/teacher", "Teacher home"),
        ("/history", "History"),
        # A route we know, pointing at a deleted class: the label stays,
        # the name is omitted — never the raw id.
        ("/school/teacher/courses/00000000-0000-0000-0000-000000000000", "Class page"),
    ],
)
async def test_sidebar_report_names_the_page_it_came_from(
    client: AsyncClient, world: dict[str, Any], path: str, expected: str,
) -> None:
    """A sidebar report carries only its URL; the console names that page
    the way the teacher saw it instead of printing a path of UUIDs."""
    url = "https://veradicai.com" + path.format(
        c=world["course_id"], h=world["assignment_id"], s=world["section_id"], p=world["practice_id"],
    )
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                          json={"kind": "broken", "page_url": url})
    assert r.status_code == 201, r.text
    detail = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert detail["page_label"] == expected
    listed = (await client.get("/v1/admin/reports?status=all", headers=auth_headers(world["admin"]))).json()
    assert listed["reports"][0]["page_label"] == expected


async def test_malformed_page_url_never_breaks_the_inbox(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """page_url is teacher-supplied and only prefix-checked; urlparse raises
    on e.g. an unclosed IPv6 bracket. One such report must not 500 the list
    (every row is labelled) or its own detail view."""
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                          json={"kind": "broken", "page_url": "https://[oops/school"})
    assert r.status_code == 201, r.text
    detail = await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))
    assert detail.status_code == 200, detail.text
    assert detail.json()["page_label"] == "Unknown page"
    listed = await client.get("/v1/admin/reports?status=all", headers=auth_headers(world["admin"]))
    assert listed.status_code == 200, listed.text


# ── Workshop reports ────────────────────────────────────────────────


async def _set_chat(problem_id: str, chat: list[dict[str, Any]], **fields: Any) -> None:
    async with get_session_factory()() as s:
        item = await s.get(QuestionBankItem, uuid.UUID(problem_id))
        assert item is not None
        item.chat_messages = chat
        for k, v in fields.items():
            setattr(item, k, v)
        await s.commit()


_CHAT = [
    {"role": "teacher", "text": "make x an integer", "ts": "2026-12-06T18:36:00Z"},
    {"role": "ai", "text": "I've rewritten the problem.", "ts": "2026-12-06T18:37:00Z", "discarded": True,
     "proposal": {"question": "(8x-5) and (4x+7)", "final_answer": "x = 89/6",
                  "solution_steps": [{"title": "Set equal", "description": "8x-5=4x+7",
                                      "figure_svg": "<svg>step</svg>"}],
                  "figure_spec": {"type": "geometry"}}},
    {"role": "teacher", "text": "still a fraction, try again", "ts": "2026-12-06T18:54:00Z"},
    {"role": "ai", "text": "I've rewritten the problem.", "ts": "2026-12-06T18:55:00Z",
     "proposal": {"question": "(9x+7) and (4x+3)", "final_answer": "x = 170/13",
                  "figure_svg": "<svg>pending</svg>"}},
]


async def test_workshop_report_snapshots_item_and_chat(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """The Dec 6 report arrived with nothing attached. From the Workshop
    the report carries the question, course, homework and the whole chat
    — the discarded proposal included — read from the database."""
    await _set_chat(world["problem_id"], _CHAT, figure_svg="<svg>q</svg>")
    r = await client.post(
        "/v1/teacher/reports", headers=auth_headers(world["teacher"]),
        json={"kind": "broken", "note": "asked 3 times, still a fraction",
              "page_url": "https://veradicai.com/x", "problem_id": world["problem_id"]},
    )
    assert r.status_code == 201, r.text
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["problem_id"] == world["problem_id"]
    assert d["problem_question"] == "Solve the system by graphing."
    assert d["course_id"] == world["course_id"] and d["course_name"] == "Algebra 1"
    # No homework on the page → the one the question was written for.
    assert d["assignment_id"] == world["assignment_id"] and d["assignment_title"] == "Solving Systems"
    assert d["submission_id"] is None and d["student_id"] is None
    ws = d["workshop_snapshot"]
    assert ws["title"] == "Graphing" and ws["final_answer"] == "(2, 3)"
    assert ws["unit_name"] == "Systems" and ws["figure_svg"] == "<svg>q</svg>"
    assert [m["role"] for m in ws["chat"]] == ["teacher", "ai", "teacher", "ai"]
    first, last = ws["chat"][1]["proposal"], ws["chat"][3]["proposal"]
    assert first["state"] == "discarded" and first["final_answer"] == "x = 89/6"
    assert first["has_figure"] is True and first["figure_svg"] is None
    # Step text kept, step figures left out.
    assert first["solution_steps"] == [{"title": "Set equal", "description": "8x-5=4x+7"}]
    assert last["state"] == "pending" and last["figure_svg"] == "<svg>pending</svg>"
    assert ws["chat_earlier_omitted"] == 0


async def test_workshop_snapshot_survives_later_edits(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """The point of a copy: clearing the chat and rewriting the question
    after the report doesn't change what the report shows."""
    await _set_chat(world["problem_id"], _CHAT)
    rid = (await client.post(
        "/v1/teacher/reports", headers=auth_headers(world["teacher"]),
        json={"kind": "broken", "problem_id": world["problem_id"]},
    )).json()["id"]
    await _set_chat(world["problem_id"], [], question="Something else entirely.", final_answer="7")
    d = (await client.get(f"/v1/admin/reports/{rid}", headers=auth_headers(world["admin"]))).json()
    assert d["problem_question"] == "Solve the system by graphing."
    assert d["workshop_snapshot"]["final_answer"] == "(2, 3)"
    assert len(d["workshop_snapshot"]["chat"]) == 4


async def test_workshop_report_uses_the_pages_homework_only_from_this_course(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    h = auth_headers(world["teacher"])
    # The practice set is on the same course: the page's homework wins.
    r = await client.post("/v1/teacher/reports", headers=h, json={
        "kind": "broken", "problem_id": world["problem_id"], "assignment_id": world["practice_id"],
    })
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["assignment_id"] == world["practice_id"] and d["assignment_title"] == "Parallel Lines"
    # An id that isn't this course's homework falls back, never stored.
    r = await client.post("/v1/teacher/reports", headers=h, json={
        "kind": "broken", "problem_id": world["problem_id"], "assignment_id": str(uuid.uuid4()),
    })
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["assignment_id"] == world["assignment_id"]


async def test_other_teacher_cannot_report_my_bank_item(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["other"]),
                          json={"kind": "broken", "problem_id": world["problem_id"]})
    assert r.status_code == 404, r.text
    lst = (await client.get("/v1/admin/reports?status=all", headers=auth_headers(world["admin"]))).json()
    assert lst["reports"] == []


async def test_deleted_bank_item_still_files_the_report(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """Deleted while the dialog was open: the teacher's message lands,
    just without the item."""
    r = await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                          json={"kind": "broken", "note": "it vanished", "problem_id": str(uuid.uuid4())})
    assert r.status_code == 201, r.text
    d = (await client.get(f"/v1/admin/reports/{r.json()['id']}", headers=auth_headers(world["admin"]))).json()
    assert d["problem_id"] is None and d["workshop_snapshot"] is None and d["note"] == "it vanished"


async def test_long_chat_keeps_the_latest_messages(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    from api.services.workshop_report import MAX_CHAT_MESSAGES

    chat = [{"role": "teacher", "text": f"ask {i}", "ts": None} for i in range(MAX_CHAT_MESSAGES + 5)]
    await _set_chat(world["problem_id"], chat)
    rid = (await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                             json={"kind": "broken", "problem_id": world["problem_id"]})).json()["id"]
    d = (await client.get(f"/v1/admin/reports/{rid}", headers=auth_headers(world["admin"]))).json()
    ws = d["workshop_snapshot"]
    assert ws["chat_earlier_omitted"] == 5
    assert ws["chat"][0]["text"] == "ask 5" and ws["chat"][-1]["text"] == f"ask {MAX_CHAT_MESSAGES + 4}"


async def test_inbox_list_leaves_the_snapshot_out(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    await _set_chat(world["problem_id"], _CHAT)
    (await client.post("/v1/teacher/reports", headers=auth_headers(world["teacher"]),
                       json={"kind": "broken", "problem_id": world["problem_id"]})).raise_for_status()
    lst = (await client.get("/v1/admin/reports?status=all", headers=auth_headers(world["admin"]))).json()
    assert "workshop_snapshot" not in lst["reports"][0]
    assert lst["reports"][0]["problem_id"] == world["problem_id"]


async def test_workshop_email_leaves_the_question_and_chat_out(
    client: AsyncClient, world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _set_chat(world["problem_id"], _CHAT, title="<b>Graphing</b>")
    _, html = await _capture_email(client, world, monkeypatch,
                                   {"kind": "broken", "problem_id": world["problem_id"]})
    assert "Graphing" not in html and "(2, 3)" not in html
    assert "Open in admin console" in html


async def test_orphaned_grading_report_is_not_flagged_workshop(
    client: AsyncClient, world: dict[str, Any],
) -> None:
    """A grading report keeps problem_id when its submission is deleted
    (submission_id → NULL): the same pointer pair a Workshop report has.
    Only the snapshot says Workshop, and both endpoints say so."""
    h_t, h_a = auth_headers(world["teacher"]), auth_headers(world["admin"])
    grading = (await client.post("/v1/teacher/reports", headers=h_t, json=_payload(world))).json()["id"]
    workshop = (await client.post("/v1/teacher/reports", headers=h_t,
                                  json={"kind": "broken", "problem_id": world["problem_id"]})).json()["id"]
    async with get_session_factory()() as s:
        await s.execute(text("DELETE FROM submissions WHERE id = :id"), {"id": world["submission_id"]})
        await s.commit()

    g = (await client.get(f"/v1/admin/reports/{grading}", headers=h_a)).json()
    assert g["submission_id"] is None and g["problem_id"] == world["problem_id"]
    assert g["has_workshop_snapshot"] is False
    w = (await client.get(f"/v1/admin/reports/{workshop}", headers=h_a)).json()
    assert w["has_workshop_snapshot"] is True
    listed = {r["id"]: r for r in (await client.get("/v1/admin/reports?status=all", headers=h_a)).json()["reports"]}
    assert listed[grading]["has_workshop_snapshot"] is False
    assert listed[workshop]["has_workshop_snapshot"] is True
