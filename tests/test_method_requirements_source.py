"""Where a question's method tags come from, and the teacher's edits.

Mirrors `requires_drawing` (tests/test_requires_drawing_source.py):
- Generated / uploaded / regenerated items: the call that wrote or read
  the question returns them — no extra call — added to the keyword net's.
- Text nobody's AI produced (a teacher's edit, an accepted Workshop
  rewrite): one time-boxed classification call INSIDE the save, unless a
  teacher has edited the tags.
- Teacher edits (the chips): allowed on locked items, recorded, and
  sticky against new wording and undo.
"""

import asyncio
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from api.core import method_requirements
from api.core.llm_schemas import GENERATE_QUESTIONS_SCHEMA, METHOD_REQUIREMENTS_SCHEMA, REGENERATE_QA_SCHEMA
from api.core.method_requirements import MethodTagIn, combine_method_requirements, teacher_tags
from api.database import get_session_factory
from api.models.question_bank import QuestionBankItem
from api.models.question_edit import FIELD_METHOD_REQUIREMENTS
from tests.conftest import auth_headers as _auth
from tests.test_question_bank_upload import TINY_PNG
from tests.test_question_edits import _edits, _own_course, _patch
from tests.test_requires_drawing_toggle import _accept_proposal, _set

pytestmark = pytest.mark.asyncio

# conftest stubs the call for every test (autouse); tests of the call
# itself restore this real one, captured at import.
_REAL_LLM = method_requirements._llm_method_requirements

NO_SOLVING = {"type": "no_solving", "phrase": "Without solving", "source": "keyword"}


async def _item(item_id: Any) -> QuestionBankItem:
    async with get_session_factory()() as s:
        return (await s.execute(
            select(QuestionBankItem).where(QuestionBankItem.id == uuid.UUID(str(item_id)))
        )).scalar_one()


def test_generation_and_regeneration_schemas_carry_the_tags() -> None:
    q = GENERATE_QUESTIONS_SCHEMA["input_schema"]["properties"]["questions"]["items"]
    assert "method_requirements" in q["required"]
    assert "method_requirements" in REGENERATE_QA_SCHEMA["input_schema"]["required"]
    menu = METHOD_REQUIREMENTS_SCHEMA["input_schema"]["properties"]["tags"]["items"]
    assert menu["properties"]["type"]["enum"] == list(method_requirements.TAG_TYPES)


def test_the_stored_tags_are_the_union_and_keep_the_nets_wording() -> None:
    q = "Without solving, decide whether the system has one solution. Give the length as a simplified radical."
    ai = [
        {"type": "no_solving", "phrase": "without solving"},  # the net found it too
        {"type": "exact_form", "phrase": "as a simplified radical"},  # only the AI
        {"type": "calculator", "phrase": "x"},  # not on the menu
    ]
    assert combine_method_requirements(q, ai) == [
        NO_SOLVING, {"type": "exact_form", "phrase": "as a simplified radical", "source": "ai"},
    ]
    # The AI can't remove what the net found, and no answer is the net alone.
    assert combine_method_requirements(q, []) == [NO_SOLVING]
    assert combine_method_requirements(q, None) == [NO_SOLVING]


@pytest.mark.parametrize(("question", "tag", "kept"), [
    # The definitions, checked on the AI's own phrase (Haiku eval, Dec 2026).
    ("Is it one-to-one? Explain your reasoning.", ("show_prove", "Explain your reasoning"), False),
    ("Explain, with reasons for every statement, why the angles match.",
     ("show_prove", "Explain, with reasons for every statement"), True),
    ("Is the ratio constant? Back up your answer with reasoning.",
     ("show_prove", "Back up your answer with reasoning"), True),
    ("Show which quadrant the angle lies in.", ("show_prove", "Show which quadrant"), False),
    ("Solve the system by graphing.", ("required_method", "by graphing"), False),
    ("Prove: AB = CD. Write a two-column proof.", ("required_method", "Write a two-column proof"), False),
    ("Solve using any algebraic method.", ("required_method", "using any algebraic method"), False),
    ("Using the data in Table 2, find the line.", ("required_method", "Using the data in Table 2"), False),
    ("Determine congruence by SSS, SAS, or neither.", ("required_method", "by SSS, SAS, or neither"), False),
    ("Find QT. Hint: use the Pythagorean theorem.", ("required_method", "use the Pythagorean theorem"), False),
    ("Use a counterexample to show it is false.", ("required_method", "Use a counterexample"), True),
    ("Write the solution set using interval notation.", ("exact_form", "using interval notation"), False),
    ("Find P. Leave your answer as a fraction.", ("exact_form", "Leave your answer as a fraction"), False),
    ("Simplify completely: $\\sqrt{72}$", ("exact_form", "Simplify completely"), False),
    ("Find x. Do not round.", ("exact_form", "Do not round"), True),
    ("Give an exact answer, not a decimal approximation.",
     ("exact_form", "Give an exact answer, not a decimal approximation"), True),
    ("Explain and justify your conclusion.", ("show_prove", "Explain and justify your conclusion"), True),
    ("Write a two-column proof using the definition of a midpoint.",
     ("required_method", "Write a two-column proof using the definition of a midpoint"), True),
    ("Find f(2) and simplify completely.", ("exact_form", "simplify completely"), True),
    # cold review of the check (Dec 17)
    ("Solve $x > 2$ and write using interval notation.", ("required_method", "using interval notation"), False),
    ("Write the line in slope-intercept form.", ("required_method", "in slope-intercept form"), False),
    ("Show algebraically that f is odd.", ("show_prove", "Show algebraically that"), True),
    ("Solve it. Show all work that you did.", ("show_prove", "Show all work that you did"), False),
    ("You may use a calculator and justify your answer.", ("show_prove", "justify your answer"), True),
    ("Is it possible to prove the triangles congruent?", ("show_prove", "prove"), False),
    ("Explain why the pattern alone does not constitute a proof.",
     ("show_prove", "explain why the pattern alone does not constitute a proof"), False),
    ("(a) Simplify: $\\frac{3}{6}$", ("exact_form", "Simplify"), False),
    ("Directions: Simplify each expression.", ("exact_form", "Simplify"), False),
    ("Completely simplify $\\sqrt{50}$.", ("exact_form", "Completely simplify"), False),
    # final review round (Dec 17)
    ("Add 1/3 + 1/6. Simplify completely.", ("exact_form", "Simplify completely"), True),
    ("Show the steps that you used.", ("show_prove", "Show the steps that you used"), False),
    ("Find the zeros using the factored form.", ("required_method", "using the factored form"), True),
    ("You do not need to justify, prove, or verify your answer.", ("show_prove", "prove"), False),
    ("Is it right by the Pythagorean theorem? Then find the hypotenuse by the Pythagorean theorem.",
     ("required_method", "by the Pythagorean theorem"), True),
    ("Solve.", ("exact_form", ""), False),
    ("Prove the triangles congruent using a two-column proof.",
     ("required_method", "using a two-column proof"), False),
    # Ben's decisions, Dec 17
    ("Solve. Check your answer by substituting it.", ("required_method", "by substituting it"), False),
    ("Solve. Check your answer by substituting it.", ("show_prove", "Check your answer"), True),
    ("Solve $x^2 = 9$, then verify your solutions.", ("show_prove", "verify your solutions"), True),
    ("Find the exact amount in the account after 5 years.", ("exact_form", "the exact amount"), False),
    ("Find its volume as an exact multiple of $\\pi$.", ("exact_form", "as an exact multiple of $\\pi$"), True),
    ("Write it in the form $c \\cdot x^n$.", ("exact_form", "in the form $c \\cdot x^n$"), False),
    ("Describe how you would use a compass and straightedge to construct a parallel line.",
     ("required_method", "use a compass and straightedge"), False),
    ("Use a graphing calculator to find the zeros.", ("required_method", "Use a graphing calculator"), False),
    ("Mentally compute $25 \\times 12$.", ("required_method", "Mentally"), False),
    ("Mentally compute $25 \\times 12$.", ("no_solving", "Mentally"), False),
    ("Work with a partner to find it.", ("required_method", "with a partner"), False),
    ("Mentally decide, without doing any algebra, whether it fits.",
     ("no_solving", "without doing any algebra"), True),
])
def test_an_ai_tag_must_meet_the_definitions(question: str, tag: tuple[str, str], kept: bool) -> None:
    from api.core.method_requirements import ai_tag_holds

    t = {"type": tag[0], "phrase": tag[1], "source": "ai"}
    assert ai_tag_holds(t, question) is kept  # type: ignore[arg-type]


def test_teacher_tags_keep_who_found_an_unchanged_tag() -> None:
    current = [NO_SOLVING, {"type": "show_prove", "phrase": "Justify", "source": "ai"}]
    out = teacher_tags(
        [MethodTagIn(type="no_solving", phrase="Without solving"),
         MethodTagIn(type="required_method", phrase="  by   elimination ")],
        current,
    )
    assert out == [
        NO_SOLVING, {"type": "required_method", "phrase": "by elimination", "source": "teacher"},
    ]
    with pytest.raises(ValueError):
        MethodTagIn(type="required_method", phrase="  ")


async def test_uploaded_worksheet_keeps_the_extractors_tags() -> None:
    from api.core.question_bank_jobs import _extract_from_files

    async def fake_vision(*_: Any, **__: Any) -> dict[str, Any]:
        return {"questions": [
            {"title": "a", "text": "Solve by elimination.", "difficulty": "easy", "requires_drawing": False,
             "method_requirements": [{"type": "required_method", "phrase": "by elimination"}]},
            {"title": "b", "text": "Solve x + 1 = 2.", "difficulty": "easy"},  # missing → no key
        ]}

    with patch("api.core.question_bank_jobs.call_claude_vision", new=AsyncMock(side_effect=fake_vision)):
        out = await _extract_from_files(
            [{"data": TINY_PNG, "media_type": "image/png"}], subject="math", user_id="u1",
        )
    assert [q.get("method_requirements") for q in out] == [
        [{"type": "required_method", "phrase": "by elimination"}], None,
    ]


async def test_a_text_edit_returns_the_ai_tags_in_the_response(
    world: dict[str, Any], client: AsyncClient,
) -> None:
    await _own_course(world)
    item_id = world["primary_id"]
    ai = [{"type": "exact_form", "phrase": "as a mixed number", "source": "ai"}]
    with patch.object(method_requirements, "_llm_method_requirements", new=AsyncMock(return_value=ai)) as llm:
        r = await _patch(client, world["teacher_token"], item_id,
                         question="Without solving, compare the lengths. Give the ratio as a mixed number.")
    assert r.status_code == 200, r.text
    llm.assert_awaited_once()
    expected = [NO_SOLVING, ai[0]]
    assert r.json()["method_requirements"] == expected
    assert (await _item(item_id)).method_requirements == expected


async def test_a_workshop_accept_rederives_and_undo_restores(
    world: dict[str, Any], client: AsyncClient,
) -> None:
    await _own_course(world)
    item_id = world["primary_id"]
    before = (await _item(item_id)).method_requirements
    r = await _accept_proposal(client, world["teacher_token"], item_id,
                               "Without solving, decide how many solutions the system has.")
    assert r.status_code == 200, r.text
    assert r.json()["method_requirements"] == [NO_SOLVING]
    r = await client.post(f"/v1/teacher/question-bank/{item_id}/revert", headers=_auth(world["teacher_token"]))
    assert r.status_code == 200, r.text
    assert (await _item(item_id)).method_requirements == before


async def test_teacher_edits_are_saved_audited_allowed_when_locked_and_sticky(
    world: dict[str, Any], client: AsyncClient,
) -> None:
    await _own_course(world)
    item_id = world["primary_id"]
    await _set(item_id, locked=True)
    tags = [{"type": "required_method", "phrase": "by elimination"}]
    r = await _patch(client, world["teacher_token"], item_id, method_requirements=tags)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method_requirements"] == [{**tags[0], "source": "teacher"}]
    assert body["method_requirements_teacher_set"] is True
    edits = [e for e in await _edits(item_id) if e.field == FIELD_METHOD_REQUIREMENTS]
    assert [(e.before, e.after) for e in edits] == [("none", "required_method: by elimination")]

    # Resending the same list records nothing more.
    r = await _patch(client, world["teacher_token"], item_id, method_requirements=tags)
    assert len([e for e in await _edits(item_id) if e.field == FIELD_METHOD_REQUIREMENTS]) == 1

    # New wording (unlocked) and an AI rewrite leave the teacher's tags alone.
    await _set(item_id, locked=False)
    with patch.object(method_requirements, "_llm_method_requirements", new=AsyncMock()) as llm:
        r = await _patch(client, world["teacher_token"], item_id, question="Without solving, compare.")
        r = await _accept_proposal(client, world["teacher_token"], item_id, "Prove it.")
    llm.assert_not_awaited()
    assert (await _item(item_id)).method_requirements == [{**tags[0], "source": "teacher"}]
    r = await client.post(f"/v1/teacher/question-bank/{item_id}/revert", headers=_auth(world["teacher_token"]))
    assert (await _item(item_id)).method_requirements == [{**tags[0], "source": "teacher"}]


async def test_new_wording_with_the_stored_tags_resent_still_retags(
    world: dict[str, Any], client: AsyncClient,
) -> None:
    """A client that sends the whole item on save resends the tags as
    stored: that is no edit of them, so new wording re-derives them."""
    await _own_course(world)
    item_id = world["primary_id"]
    stored = (await _item(item_id)).method_requirements
    r = await _patch(client, world["teacher_token"], item_id,
                     question="Without solving, decide how many solutions.",
                     method_requirements=[{"type": t["type"], "phrase": t["phrase"]} for t in stored])
    assert r.status_code == 200, r.text
    assert r.json()["method_requirements"] == [NO_SOLVING]
    assert r.json()["method_requirements_teacher_set"] is False


async def test_a_method_without_its_wording_is_rejected(world: dict[str, Any], client: AsyncClient) -> None:
    await _own_course(world)
    for bad in ([{"type": "required_method", "phrase": " "}], [{"type": "calculator", "phrase": "x"}],
                [{"type": "exact_form", "phrase": "exact"}] * 9):
        r = await _patch(client, world["teacher_token"], world["primary_id"], method_requirements=bad)
        assert r.status_code == 422


async def test_an_edit_committed_during_the_call_is_never_overwritten(
    world: dict[str, Any], client: AsyncClient,
) -> None:
    await _own_course(world)
    item_id = world["primary_id"]
    mine = [{"type": "exact_form", "phrase": "exact", "source": "teacher"}]

    async def slow(*_: Any, **__: Any) -> list[Any]:
        await _set(item_id, method_requirements=mine, method_requirements_teacher_set=True)
        return [{"type": "show_prove", "phrase": "Prove", "source": "ai"}]

    with patch.object(method_requirements, "_llm_method_requirements", new=AsyncMock(side_effect=slow)):
        r = await _patch(client, world["teacher_token"], item_id, question="Prove that $x = 2$.")
    assert r.status_code == 200, r.text
    assert r.json()["method_requirements"] == mine
    assert (await _item(item_id)).method_requirements == mine


async def test_a_slow_or_failed_call_leaves_the_keyword_net(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(method_requirements, "_llm_method_requirements", _REAL_LLM)
    monkeypatch.setattr(method_requirements, "_CLASSIFY_TIMEOUT_S", 0.01)

    async def hang(*_: Any, **__: Any) -> dict[str, Any]:
        await asyncio.sleep(1)
        return {"tags": []}

    q = "Without solving, decide."
    with patch("api.core.llm_client.call_claude_json", new=AsyncMock(side_effect=hang)):
        assert await method_requirements.classify_method_requirements(q) == [NO_SOLVING]
    with patch("api.core.llm_client.call_claude_json", new=AsyncMock(side_effect=RuntimeError("down"))):
        assert await method_requirements.classify_method_requirements(q) == [NO_SOLVING]
    with patch("api.core.llm_client.call_claude_json", new=AsyncMock(return_value={"tags": "junk"})):
        assert await method_requirements.classify_method_requirements(q) == [NO_SOLVING]


def test_grading_never_calls_the_classifier() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "api"
    callers = {
        p.relative_to(root).as_posix() for p in root.rglob("*.py")
        if "classify_method_requirements(" in p.read_text() and p.name != "method_requirements.py"
    }
    assert callers == {"core/question_derived.py"}


async def _regenerate(on_call: Any = None, on_distractors: Any = None) -> QuestionBankItem:
    import api.core.question_bank_generation as qbg
    from api.models.course import Course
    from tests.test_single_answer_practice import _world

    w = await _world("homework")
    async with get_session_factory()() as s:
        item = QuestionBankItem(
            course_id=w["course"], unit_id=w["unit"], originating_assignment_id=w["assignment"],
            title="t", question="old", final_answer="1", status="approved", source="generated",
        )
        s.add(item)
        await s.commit()
        item_id = item.id

    async def reply(*_: Any, **__: Any) -> dict[str, Any]:
        if on_call:
            await on_call(item_id)
        return {"title": "t", "question": "Without solving, decide. Give the exact value.",
                "solution_steps": [], "final_answer": "1", "requires_drawing": False,
                "method_requirements": [{"type": "exact_form", "phrase": "the exact value"}]}

    async def distractors(*_: Any, **__: Any) -> list[str]:
        if on_distractors:
            await on_distractors(item_id)
        return ["2", "3", "4"]

    with (
        patch("api.core.question_bank_generation.call_claude_json", AsyncMock(side_effect=reply)),
        patch("api.core.question_bank_generation.generate_distractors", AsyncMock(side_effect=distractors)),
    ):
        async with get_session_factory()() as s:
            item = (await s.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))).scalar_one()
            course = (await s.execute(select(Course).where(Course.id == w["course"]))).scalar_one()
            await qbg.regenerate_one(s, item, course, instructions=None, user_id=w["teacher"])
            await s.commit()
    return await _item(item_id)


async def test_regenerate_stores_the_calls_tags_with_the_nets() -> None:
    item = await _regenerate()
    assert [(t["type"], t["source"]) for t in item.method_requirements] == [
        ("no_solving", "keyword"), ("exact_form", "keyword"),
    ]
    assert item.previous_method_requirements == []


async def test_regenerate_never_overwrites_tags_a_teacher_set_during_the_call() -> None:
    mine = [{"type": "show_prove", "phrase": "decide", "source": "teacher"}]

    async def teacher_edits(item_id: Any) -> None:
        await _set(item_id, method_requirements=mine, method_requirements_teacher_set=True)

    item = await _regenerate(teacher_edits)
    assert item.method_requirements == mine


async def test_regenerate_holds_no_lock_through_its_last_model_call() -> None:
    """A teacher's save during the distractor call commits at once (it
    would hang on a row lock taken earlier) and wins."""
    mine = [{"type": "show_prove", "phrase": "decide", "source": "teacher"}]

    async def teacher_edits(item_id: Any) -> None:
        await asyncio.wait_for(
            _set(item_id, method_requirements=mine, method_requirements_teacher_set=True), timeout=5,
        )

    item = await _regenerate(on_distractors=teacher_edits)
    assert item.method_requirements == mine
