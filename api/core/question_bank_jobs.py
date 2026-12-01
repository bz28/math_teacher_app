"""Question bank generation jobs: the worker that runs a generation job.

A job is scheduled by the routes layer as a fire-and-forget asyncio task
with its own DB session (the request session is closed by the time the
task runs). It writes problems (or reads them from an uploaded
worksheet), draws and checks each one's figure (question_bank_generation),
solves them, and saves them as pending bank items on the job's homework.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core import question_bank_generation as figures
from api.core.assignment_generation import generate_questions, generate_solutions
from api.core.document_vision import (
    MAX_TOTAL_SOURCE_B64_BYTES,
    MAX_VISION_IMAGES,
    build_attachment_metadata,
    fetch_source_documents,
)
from api.core.drawing_requirement import combine_requires_drawing
from api.core.image_utils import to_content_block
from api.core.llm_client import MODEL_REASON, LLMMode, call_claude_vision
from api.core.llm_schemas import GENERATE_QUESTIONS_SCHEMA
from api.core.part_labels import PRACTICE_SINGLE_ANSWER_RULE, is_multi_part
from api.core.practice import generate_distractors
from api.core.prompts import load_prompt
from api.core.subjects import get_config
from api.database import get_session_factory
from api.models.assignment import Assignment
from api.models.course import Course
from api.models.question_bank import (
    FORMAT_FRQ,
    FORMAT_MCQ,
    QuestionBankGenerationJob,
    QuestionBankItem,
)
from api.models.unit import Unit

logger = logging.getLogger(__name__)


# Track in-flight tasks so they aren't garbage-collected mid-flight.
_inflight_jobs: set[asyncio.Task[None]] = set()

# Commit every N persisted questions during bulk generation so the
# frontend polling banner ticks visibly without N+1 transactions.
_PROGRESS_BATCH = 5


def schedule_generation_job(job_id: uuid.UUID) -> None:
    """Schedule a generation job to run as a fire-and-forget task.

    Called from the route handler after the job row is committed. The
    task picks up the job, runs Claude, writes results, and updates the
    job's status. Lost if the process restarts mid-task — acceptable
    for v1.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("No running event loop — cannot schedule generation job %s", job_id)
        return

    task = loop.create_task(_run_job(job_id))
    _inflight_jobs.add(task)
    task.add_done_callback(_inflight_jobs.discard)


async def _run_job(job_id: uuid.UUID) -> None:
    """The actual generation worker. Owns its own DB session."""
    factory = get_session_factory()
    async with factory() as db:
        job = (await db.execute(
            select(QuestionBankGenerationJob).where(QuestionBankGenerationJob.id == job_id)
        )).scalar_one_or_none()
        if not job:
            logger.error("Generation job %s not found", job_id)
            return

        try:
            await _run_generation(db, job)
        except Exception as e:
            logger.exception("Generation job %s failed", job_id)
            job.status = "failed"
            # error_message is rendered to the teacher verbatim. Only our
            # own copy is written for her — a provider error reads
            # "Claude Vision API error: Error code: 400 - {'type': ...}",
            # which tells her nothing and leaks our internals into a red
            # banner. The real text is in the log above.
            job.error_message = (
                str(e)[:1000]
                if isinstance(e, TeacherFacingGenerationError)
                else "Generation failed before any questions came back. "
                     "Try again — if it keeps failing on the same files, "
                     "try fewer or smaller ones."
            )
            job.updated_at = datetime.now(UTC)
            await db.commit()


_EXTRACT_WORKSHEET_TEMPLATE = load_prompt("bank_extract_worksheet")


async def _extract_from_files(
    files: list[dict[str, str]],
    *,
    subject: str,
    user_id: str,
    constraint: str | None = None,
    call_metadata: dict[str, Any] | None = None,
    generation_job_id: str | None = None,
) -> list[dict[str, str]]:
    """Extract problems from worksheet pages (images or PDFs) via Claude.

    Returns list of {"title", "text", "difficulty"} — same shape as
    generate_questions() so the downstream pipeline is unchanged.

    `constraint` is an optional natural-language scope hint from the
    teacher (e.g. "Q1-13 odd"). When set, it's appended to the system
    prompt so the model only pulls problems matching it.
    """
    cfg = get_config(subject)
    system_prompt = _EXTRACT_WORKSHEET_TEMPLATE.format(
        professor_role=cfg["professor_role"],
    )

    scoped = (constraint or "").strip()
    if scoped:
        system_prompt += (
            "\n\nThe teacher specified which problems to pull — treat this "
            "as the source of truth and skip everything else:\n"
            f'"{scoped}"'
        )

    content: list[dict[str, Any]] = [
        to_content_block(f["media_type"], f["data"]) for f in files
    ]
    content.append({
        "type": "text",
        "text": (
            f"{system_prompt}\n\n"
            "Extract all problems from the worksheet pages above."
        ),
    })

    result = await call_claude_vision(
        content,
        mode=LLMMode.BANK_EXTRACT,
        tool_schema=GENERATE_QUESTIONS_SCHEMA,
        user_id=user_id,
        model=MODEL_REASON,
        max_tokens=4096,
        call_metadata=call_metadata,
        generation_job_id=generation_job_id,
        prompt_ids=("bank_extract_worksheet",),
    )

    questions: list[Any] = result.get("questions", [])  # type: ignore[assignment]
    normalized = []
    for q in questions:
        if not isinstance(q, dict) or "text" not in q:
            continue
        entry = {
            "title": str(q.get("title") or "")[:120],
            "text": str(q["text"]),
            "difficulty": str(q.get("difficulty", "medium")),
        }
        if isinstance(q.get("requires_drawing"), bool):
            entry["requires_drawing"] = q["requires_drawing"]
        normalized.append(entry)
    return normalized


class TeacherFacingGenerationError(RuntimeError):
    """A generation failure whose message is written for the teacher.

    `job.error_message` is rendered to her verbatim, so the type marks
    which failures are safe to show. Anything else — a provider 400, a
    parse failure, a timeout — carries wording aimed at us ("Claude
    Vision API error: Error code: 400 - {'type': ...}") and gets replaced
    before it reaches her.
    """


def _empty_result_message(docs_selected: int, docs_used: int) -> str:
    """What to tell the teacher when generation returns nothing.

    The old copy always blamed her instructions. When some of her source
    documents were left behind — over the per-call count or the request
    size budget — that is worth naming, because it's the part she can
    act on and she was never shown those limits. It's offered as a
    likely cause rather than the cause: the model can also return
    nothing on a selection that fit perfectly well, so the instructions
    hint stays.
    """
    raw_budget_mb = round(MAX_TOTAL_SOURCE_B64_BYTES * 3 / 4 / 1024 / 1024)
    if docs_used < docs_selected:
        skipped = docs_selected - docs_used
        return (
            f"The AI didn't return any questions. {skipped} of your "
            f"{docs_selected} source files weren't sent — a generation "
            f"carries {MAX_VISION_IMAGES} files, up to about "
            f"{raw_budget_mb}MB in total — which may be why. Try again "
            "with fewer or smaller files selected, or adjust your "
            "instructions."
        )
    return (
        "The AI didn't return any questions. Try adjusting your "
        "instructions or selecting different source documents."
    )


_REPLACEMENT_RULE = load_prompt("bank_replacement_rule")


def shortfall_note(asked: int, kept: int) -> str:
    """The note the teacher gets when a set comes back short: a slot that
    didn't pass its checks (most often a diagram that couldn't be checked;
    also a repeat, or a replacement that didn't come) is left out, never
    filled with a problem off the topic's geometry."""
    left = asked - kept
    return (
        f"{kept} of {asked} problems are ready. {left} more didn't pass our checks (usually a diagram "
        f"that couldn't be confirmed), so {'it was' if left == 1 else 'they were'} left out — "
        "generate again for more."
    )


def job_notice(job: Any) -> str | None:
    """The note a finished job shows the teacher beside its problems, as its
    own field (not an error: the job is done): a generated set that came
    back short says how many were left out (`shortfall_note`)."""
    if job.status != "done" or job.mode == "upload":
        return None
    asked, kept = int(job.requested_count or 0), int(job.produced_count or 0)
    return shortfall_note(asked, kept) if 0 < asked and kept < asked else None


@dataclass(frozen=True)
class ProblemRequest:
    """What a generation job asks for: everything a call for problems takes
    but the count and the rule for that call."""

    unit_name: str
    course_name: str
    subject: str
    user_id: str
    images: list[dict[str, str]] | None = None
    constraint_text: str | None = None
    assignment_title: str | None = None
    params: dict[str, Any] | None = None
    call_metadata: dict[str, Any] | None = None
    job_id: str | None = None


def _normalized(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _without_repeats(new: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`new` less any problem whose text (spacing and case aside) is already
    in `kept` or earlier in `new`."""
    seen = {_normalized(q.get("text")) for q in kept}
    out = []
    for q in new:
        key = _normalized(q.get("text"))
        if key not in seen:
            seen.add(key)
            out.append(q)
    return out


async def _ask_for_problems(
    request: ProblemRequest, count: int, rule: str, kept: list[dict[str, Any]], *, failed: str,
) -> list[dict[str, Any]]:
    """`count` more problems under `rule`, told which problems the set
    already has so none comes back twice. A failed call returns none (logged
    as `failed`): the problems already kept still ship."""
    already = (
        "The set already has these problems; do not repeat any of them:\n"
        + "\n".join(f"- {q.get('text') or ''}" for q in kept)
    ) if kept else ""
    try:
        more = cast(list[dict[str, Any]], await generate_questions(
            unit_name=request.unit_name,
            count=count,
            course_name=request.course_name,
            subject=request.subject,
            user_id=request.user_id,
            images=request.images,
            extra_instructions="\n\n".join(t for t in (request.constraint_text, rule, already) if t),
            assignment_title=request.assignment_title,
            params=request.params,
            call_metadata=request.call_metadata,
            generation_job_id=request.job_id,
        ))
    except Exception:
        logger.exception("Job %s: %s", request.job_id, failed)
        return []
    for q in more:
        figures.apply_card(q)
    return more


async def generate_checked_problems(
    request: ProblemRequest, *, count: int, docs_selected: int = 0,
) -> list[dict[str, Any]]:
    """Generate problems and draw each one's figure, checked against its fact
    card. A problem that wants a figure (`_needs_figure`: the AI wrote a card
    or drafted a figure, or it refers to one) and ends without a checked
    one (after its redraw and fresh drawing), or repeats another problem, is
    replaced once. A slot whose replacement has the same flaw is left out,
    never handed to the teacher broken nor filled with a problem that only
    tells the geometry as a story: the set comes back short, and the job
    tells the teacher (`job_notice`). Each call for more
    problems is told the ones already kept, and an exact repeat is dropped."""
    question_dicts: list[dict[str, Any]] = cast(list[dict[str, Any]], await generate_questions(
        unit_name=request.unit_name,
        count=count,
        course_name=request.course_name,
        subject=request.subject,
        user_id=request.user_id,
        images=request.images,
        extra_instructions=request.constraint_text,
        assignment_title=request.assignment_title,
        params=request.params,
        call_metadata=request.call_metadata,
        generation_job_id=request.job_id,
    ))
    if not question_dicts:
        # Reached only when the call SUCCEEDED and came back empty — a real
        # API failure propagates with its own cause rather than arriving
        # here disguised as "no questions".
        raise TeacherFacingGenerationError(_empty_result_message(docs_selected, len(request.images or [])))
    for q in question_dicts:
        figures.apply_card(q)

    def lacks(q: dict[str, Any]) -> bool:
        return figures._lacks_figure(q)

    job_id, asked = request.job_id, len(question_dicts)
    question_dicts = _without_repeats(question_dicts, [])
    await figures._draw_figures(question_dicts, user_id=request.user_id, generation_job_id=job_id)
    kept = [q for q in question_dicts if not lacks(q)]
    missing = asked - len(kept)
    if not missing:
        return kept
    logger.warning(
        "Job %s: replacing %d problem(s) that need a figure they don't have, or repeat another", job_id, missing,
    )
    replacements = await _ask_for_problems(
        request, missing, _REPLACEMENT_RULE, kept, failed="replacement call failed; keeping the rest",
    )
    await figures._draw_figures(replacements, user_id=request.user_id, generation_job_id=job_id)
    kept += _without_repeats([q for q in replacements if not lacks(q)], kept)[:missing]
    if len(kept) < asked:
        logger.warning("Job %s: left out %d problem(s) with no figure that could be checked", job_id,
                       asked - len(kept))
    if not kept:
        raise TeacherFacingGenerationError(
            "Every generated problem needed a figure that couldn't be drawn. Try again."
        )
    return kept


async def solve_checked_problems(
    question_dicts: list[dict[str, Any]],
    *,
    subject: str,
    user_id: str,
    job_id: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Solve each problem, then, per problem in parallel: drop a figure that
    prints the answer (it was drawn before the problem was solved), and
    check each step's figure (read, checked against the problem's figure
    and facts, one redraw, else the step keeps no figure). A problem that
    needs a figure and lost it is left out (the set comes back short, with
    the job's note to the teacher). Returns the kept problems and their
    solutions."""
    solutions = await generate_solutions(
        question_dicts, subject=subject, user_id=user_id, generation_job_id=job_id,
    )
    sem = asyncio.Semaphore(5)

    async def check(q: dict[str, Any], s: dict[str, Any]) -> str | None:
        """Why the problem must be left out, or None."""
        if s.get("final_answer"):
            s["final_answer"] = figures.real_newlines(s["final_answer"])
        lost = None
        wanted = figures._needs_figure(q)
        if figures._is_construction(q.get("figure_spec")):
            kept_spec, kept_svg, issues = figures._check_figure(
                q["figure_spec"], q.get("text") or "", final_answer=s.get("final_answer") or "",
                facts=q.get("figure_facts"),
            )
            if issues:
                logger.warning("Job %s: figure dropped after solving: %s", job_id, "; ".join(issues))
            q["figure_spec"], q["figure_svg"] = kept_spec, kept_svg
            if not kept_svg:
                q["figure_facts"] = None
            if issues and wanted and not kept_svg:
                lost = "; ".join(issues)
        if lost is None and wanted is False and not q.get("figure_svg"):
            unseen = figures.answer_names_unseen_angles(q.get("text") or "", s.get("final_answer") or "")
            if unseen:
                # Eval 1 job 35f87339 p1: "Name one pair of alternate interior
                # angles" with no figure; the answer was "∠4 and ∠6".
                lost = f"the answer names angles the problem doesn't show: {', '.join(unseen)}"
        if lost is None and isinstance(s.get("steps"), list) and s["steps"]:
            async with sem:
                s["steps"], drops, _ = await figures._render_step_figures_with_retry(
                    s["steps"], question_text=q.get("text") or "", question_spec=q.get("figure_spec"),
                    mode=LLMMode.GENERATE_QUESTIONS, user_id=user_id, facts=q.get("figure_facts"),
                    generation_job_id=job_id,
                )
            for i, why in drops.items():
                logger.info("Job %s: step %d keeps no figure: %s", job_id, i, "; ".join(why))
        return lost

    lost = await asyncio.gather(*(check(q, s) for q, s in zip(question_dicts, solutions)))
    if not any(lost):
        return question_dicts, solutions
    logger.warning(
        "Job %s: left out %d problem(s) after solving: %s",
        job_id, sum(map(bool, lost)), " | ".join(w for w in lost if w),
    )
    kept_qs = [q for q, w in zip(question_dicts, lost) if not w]
    kept_sols = [s for s, w in zip(solutions, lost) if not w]
    if not kept_qs:
        raise TeacherFacingGenerationError(
            "Every generated problem was left out after solving: its figure gave away the answer, "
            "or it couldn't be answered as written. Try again."
        )
    return kept_qs, kept_sols


async def _run_generation(db: AsyncSession, job: QuestionBankGenerationJob) -> None:
    """Run the actual Claude calls and persist results.

    Status transitions: queued -> running -> done (or failed via _run_job).
    """
    job.status = "running"
    job.updated_at = datetime.now(UTC)
    await db.commit()

    # Course context for the prompt
    course = (await db.execute(
        select(Course).where(Course.id == job.course_id)
    )).scalar_one()

    # Unit name for the AI prompt. unit_id is required at the model
    # layer (Uncategorized was removed); a missing unit row would mean
    # an unrelated bug, so fall back to the course name without
    # masking the issue and let the prompt go out.
    unit = (await db.execute(
        select(Unit).where(Unit.id == job.unit_id)
    )).scalar_one_or_none()
    unit_name = unit.name if unit else course.name

    assignment_title, assignment_type = (await db.execute(
        select(Assignment.title, Assignment.type).where(Assignment.id == job.originating_assignment_id)
    )).one_or_none() or (None, None)
    is_practice = assignment_type == "practice"

    # 1. Get question texts — either extract from uploaded images or
    # generate via AI, depending on job mode.
    if job.mode == "upload":
        # Upload mode: extract problems from worksheet pages stored on
        # the job row. Files are [{data, media_type}] — JPEG, PNG, or PDF.
        raw_files = job.uploaded_images or []
        if not raw_files:
            raise RuntimeError("No files found on upload job")
        question_dicts = await _extract_from_files(
            raw_files,
            subject=course.subject,
            user_id=str(job.created_by_id),
            constraint=job.constraint,
            # Observability only: how many uploaded pages were fed to the
            # model. Upload pages carry no filename and aren't capped, so
            # this is a pure page count (selected == used).
            call_metadata=build_attachment_metadata(len(raw_files), raw_files),
            generation_job_id=str(job.id),
        )
        if not question_dicts:
            raise TeacherFacingGenerationError(
                "No problems could be extracted from the uploaded pages. "
                "Make sure the photos or PDF are clear and contain readable problems."
            )
        # Set requested_count to actual extracted count (was 0 at creation)
        job.requested_count = len(question_dicts)
    else:
        # Generate mode: AI invents new questions
        doc_ids = [uuid.UUID(d) for d in (job.source_doc_ids or [])]
        images = await fetch_source_documents(
            db, doc_ids, job.course_id, max_images=MAX_VISION_IMAGES,
        )
        # Observability only: record which docs (and how many of N
        # selected) actually reached the model, so the admin views can
        # flag a run the MAX_VISION_IMAGES cap silently truncated. Not
        # part of the prompt — the model's input is unchanged.
        doc_metadata = build_attachment_metadata(len(doc_ids), images) if doc_ids else None

        constraint_text = job.constraint
        if job.parent_question_id:
            parent = (await db.execute(
                select(QuestionBankItem).where(QuestionBankItem.id == job.parent_question_id)
            )).scalar_one_or_none()
            if not parent:
                raise TeacherFacingGenerationError(
                    "Parent question was deleted before its variations could be generated"
                )
            seed_block = (
                "Generate questions that are SIMILAR TO but DIFFERENT FROM "
                "this reference question. Match the same topic, difficulty, "
                "and pedagogical style, but use different numbers, contexts, "
                "or framing so each variation is its own problem.\n\n"
                f"Reference question:\n{parent.question}"
            )
            # If the parent has a structured figure, hand its spec to
            # the model so the variations stay figure-coherent (same
            # layout, different numbers). Without this, a
            # triangle-with-figure parent commonly spawned children
            # that either dropped the figure entirely or invented a
            # structurally different one — the variation tree was
            # figure-incoherent by construction.
            if parent.figure_spec:
                import json as _json
                seed_block += (
                    "\n\nThe reference question has a figure. Each "
                    "variation keeps the same layout and point names "
                    "and draws a new figure_spec for its own numbers.\n\n"
                    f"Reference figure_spec (for layout reference):\n"
                    f"{_json.dumps(parent.figure_spec, indent=2)}"
                )
            constraint_text = (
                f"{seed_block}\n\nAdditional constraint: {job.constraint}"
                if job.constraint else seed_block
            )
        if is_practice:
            # Practice is answered one value at a time (part_labels.py).
            # Last, so it reads as the final word over the teacher's brief
            # and any reference question. An upload is copied verbatim, so
            # it only gets the backstop.
            constraint_text = (
                f"{constraint_text}\n\n{PRACTICE_SINGLE_ANSWER_RULE}"
                if constraint_text else PRACTICE_SINGLE_ANSWER_RULE
            )

        # The set's title is often the only place its topic is named
        # (units are commonly just "Unit 3"). A variation already carries
        # its topic in the reference question, so it goes without.
        if job.parent_question_id:
            assignment_title = None

        request: ProblemRequest = ProblemRequest(
            unit_name=unit_name,
            course_name=course.name,
            subject=course.subject,
            user_id=str(job.created_by_id),
            images=images or None,
            constraint_text=constraint_text,
            assignment_title=assignment_title,
            params=job.params,
            call_metadata=doc_metadata,
            job_id=str(job.id),
        )
        question_dicts = await generate_checked_problems(
            request, count=job.requested_count, docs_selected=len(doc_ids),
        )

    # 2. Solve each question in parallel (capped concurrency inside), then
    # check what the answer and the steps add to each figure.
    question_dicts, solutions = await solve_checked_problems(
        question_dicts, subject=course.subject, user_id=str(job.created_by_id), job_id=str(job.id),
    )

    # 2b. Generate 3 MCQ distractors per question. Stored on the bank
    # item so the school-student practice loop can serve MCQs with
    # zero LLM calls per kid — the teacher pays for distractor
    # generation once at publish time. Capped concurrency mirrors the
    # solve step. On failure for any one item we keep an empty list
    # rather than blocking the whole job; the consuming endpoint can
    # decide how to render that case.
    distractors_sem = asyncio.Semaphore(5)

    async def make_distractors(idx: int, q: dict[str, Any], s: dict[str, Any]) -> list[str]:
        final = s.get("final_answer")
        if not final or final.startswith("(solution failed"):
            return []
        # A multi-part practice problem would be a give-away MCQ: its
        # wrong options answer one part, the right one answers all.
        if is_practice and is_multi_part(q["text"], final):
            return []
        async with distractors_sem:
            try:
                return await generate_distractors(
                    q["text"],
                    final,
                    user_id=str(job.created_by_id),
                    subject=course.subject,
                    generation_job_id=str(job.id),
                )
            except Exception:
                logger.warning("Distractor generation failed for question %d in job %s", idx, job.id)
                return []

    distractor_lists = await asyncio.gather(
        *[make_distractors(i, q, s) for i, (q, s) in enumerate(zip(question_dicts, solutions))]
    )

    # 3. Persist as bank items (status = pending). Commit in batches of
    # _PROGRESS_BATCH so the frontend's polling banner shows real progress
    # without N+1 transactions on every single question.
    source_doc_id_strs = (
        [str(d) for d in job.source_doc_ids] if job.source_doc_ids else None
    )
    # Provenance: upload → imported, generate-similar → practice, else generated
    if job.mode == "upload":
        item_source = "imported"
    elif job.parent_question_id:
        item_source = "practice"
    else:
        item_source = "generated"

    # Whether to mark each persisted item as MCQ. Only honors the
    # teacher's request when the item also has 3 successful distractors
    # — without them there's nothing to render as MCQ choices. The
    # frontend detects the requested-vs-persisted mismatch
    # (job.params.format='mcq' but item.format='frq') and surfaces a
    # retry banner; no DB-side error path needed.
    requested_mcq = bool(job.params and job.params.get("format") == FORMAT_MCQ)

    # created_at is the only record of a set's order: the review queue lists
    # by it and approval files each problem by it. The column default is the
    # transaction's start time, so a whole batch would tie and come back in
    # any order: a worksheet's problem 6 could land first. One millisecond
    # apart (the finest a browser's Date compares) keeps the order the
    # problems were read or written in.
    made_at = datetime.now(UTC)

    for idx, (q, s) in enumerate(zip(question_dicts, solutions), start=1):
        item_distractors = distractor_lists[idx - 1] or None
        item_format = (
            FORMAT_MCQ
            if requested_mcq and item_distractors and len(item_distractors) == 3
            else FORMAT_FRQ
        )
        # Render the figure if the model produced a spec. Failures
        # degrade gracefully — we drop the spec and keep the question
        # rather than failing the whole batch over one bad figure.
        # The teacher still sees the question in the workshop and
        # can regenerate or accept-as-text-only.
        # Generated figures were drawn above; an upload carries none.
        figure_spec, figure_svg = q.get("figure_spec"), q.get("figure_svg")

        item = QuestionBankItem(
            course_id=job.course_id,
            unit_id=job.unit_id,
            # Stamp every produced item with the job's originating HW.
            # This is how the HW detail banner filters pending items
            # and how approved items know which HW to auto-attach to.
            originating_assignment_id=job.originating_assignment_id,
            title=q.get("title") or None,
            question=q["text"],
            # The generation/extraction call's own answer (it wrote or read
            # the question — no extra call), OR'd with the regex.
            requires_drawing=combine_requires_drawing(q["text"], q.get("requires_drawing")),
            solution_steps=s.get("steps") or None,
            final_answer=s.get("final_answer") or "",
            distractors=item_distractors,
            difficulty=q.get("difficulty") or "medium",
            format=item_format,
            status="pending",
            source_doc_ids=source_doc_id_strs,
            generation_prompt=job.constraint,
            created_by_id=job.created_by_id,
            parent_question_id=job.parent_question_id,
            source=item_source,
            figure_spec=figure_spec,
            figure_svg=figure_svg,
            figure_facts=q.get("figure_facts") if figure_svg else None,
            created_at=made_at + timedelta(milliseconds=idx),
        )
        db.add(item)
        if idx % _PROGRESS_BATCH == 0:
            job.produced_count = idx
            job.updated_at = datetime.now(UTC)
            await db.commit()

    job.status = "done"
    job.produced_count = len(question_dicts)
    # A set that came back short says so (`job_notice`, read from the counts
    # by the API): not an error, the job is done.
    job.updated_at = datetime.now(UTC)
    await db.commit()
    logger.info("Generation job %s produced %d questions", job.id, len(question_dicts))
