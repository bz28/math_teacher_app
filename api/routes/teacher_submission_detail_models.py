"""Response models for the teacher submission detail routes."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from api.routes.teacher_assignments import TeacherGraphCheck
from api.schemas.extraction import SubmissionFileOut


class TeacherSubmissionStep(BaseModel):
    """One line of student work, attributed to a specific HW problem.

    `latex` and `plain_english` carry the *current* (edited if the
    student corrected it, else original Vision) view — so the teacher
    grading row renders the same content the AI grader saw.

    When the student edited this step on the post-submit confirm
    screen, `edited` is True and `original_plain_english` /
    `original_latex` carry the Vision read so the review page can
    surface a "view original" disclosure on demand.
    """

    latex: str
    plain_english: str
    edited: bool = False
    original_latex: str | None = None
    original_plain_english: str | None = None


class TeacherSubmissionDrawing(BaseModel):
    """One drawing the extractor inventoried for this problem — or the
    record that a required one is missing (`present=False`). Shown
    beside the student's steps so the teacher sees the same drawing
    facts the grader was given."""

    kind: str
    present: bool
    description: str
    plotted_elements: list[str] = []
    labeled_points: list[str] = []
    answer_on_drawing: str | None = None
    # True when a cropped second look confirmed the inventory.
    verified: bool = False
    # True when that second look couldn't confirm the first pass — shown
    # as "couldn't confirm", never as checked. `unconfirmed_reason` says
    # why: "not_found" (no drawing where reported; also every row written
    # before the reason existed) or "labeled_points_disagree" (the crop
    # read different coordinates, in `zoomed_labeled_points`).
    unconfirmed: bool = False
    unconfirmed_reason: str | None = None
    zoomed_labeled_points: list[str] = []


class TeacherSubmissionDetailProblem(BaseModel):
    bank_item_id: str
    position: int
    question: str
    final_answer: str | None  # the teacher-side answer key (correct answer)
    student_answer: str | None  # what the student typed for this problem
    # Full step-by-step extraction filtered to this problem's
    # position. Empty list when the student left this problem blank or
    # the extractor couldn't attribute any step. The whole-submission
    # extraction lives on Submission.extraction; we slice it here so
    # the frontend doesn't need to filter client-side.
    student_steps: list[TeacherSubmissionStep] = []
    # The question asks the student to draw (graph, sketch, table of
    # values…). Only these problems get drawings inventoried and graded.
    requires_drawing: bool = False
    # Drawings the extractor inventoried for this problem. Empty on rows
    # extracted before the channel existed.
    drawings: list[TeacherSubmissionDrawing] = []
    # 1-based page(s) of `Submission.files` this problem's work was
    # written on, derived from the extraction's `page_index` and
    # range-checked against the real file count. Empty when the extractor
    # didn't tag it (every row from before page labelling) — the UI hides
    # the marker rather than guessing, because a wrong page number is
    # worse than none.
    pages: list[int] = []
    # Units in the read final answer that appear in none of this
    # problem's steps — most likely added by the reader from the
    # question ("15.76" read as "15.76 ft"). A pointer to check the
    # photo, not a verdict; see api/core/answer_units.py.
    units_not_in_work: list[str] = []
    # What this problem is worth on this homework (homework_points).
    points: int = 0
    # The drawing check, item by item, when this problem was graded in
    # two parts (graph_grading). None on every other problem.
    graph: TeacherGraphCheck | None = None


class TeacherSubmissionAttempt(BaseModel):
    """An earlier turn-in of this submission, which a newer one replaced
    (`SubmissionAttempt`): a retake of flagged photos ("retake"), or a
    turn-in after the teacher reopened the homework ("reopen"). What the
    teacher needs to see what changed: how many pages, when they came in,
    what the student said was wrong with that reading, and — for a reopen
    — the grade it had. The photos are fetched only when she opens them
    (`GET /submissions/{id}/attempts/{number}/files`), so a detail load
    doesn't carry every set of pages. The reading, the whole grade row
    and the understanding check are kept on the attempt for audit."""

    number: int
    reason: Literal["retake", "reopen"]
    file_count: int = 0
    submitted_at: datetime
    is_late: bool = False
    extraction_flagged_at: datetime | None = None
    extraction_flag_note: str | None = None
    replaced_at: datetime
    # The grade the attempt had when it was replaced (a reopen only): the
    # score after any late penalty, and whether the student had seen it.
    final_score: float | None = None
    grade_published: bool = False


class TeacherSubmissionDetail(BaseModel):
    submission_id: str
    assignment_id: str
    assignment_title: str
    student_id: str
    student_name: str
    student_email: str
    submitted_at: datetime
    is_late: bool
    # Lateness against this student's effective due date (late_policy):
    # how late, the percent of the score the homework's policy takes off
    # for that (10 per started day under penalty_per_day), the points the
    # live grade actually had taken off (0 when waived, ungraded, or a
    # score already at 0), and whether the teacher waived it.
    due_at: datetime | None = None
    days_late: int = 0
    late_penalty_percent: float = 0.0
    late_penalty: float = 0.0
    late_penalty_waived: bool = False
    # The pages the student submitted, as presigned URLs to the photo
    # bucket (`photo_store.page_out`). Null only on rows pre-dating the
    # multi-file column.
    files: list[SubmissionFileOut] | None
    problems: list[TeacherSubmissionDetailProblem]
    # Extracted lines that belong to no problem on this assignment. The
    # grader receives these as context, so the review page has to be able
    # to show them — see the bucketing note in `get_submission_detail`.
    other_work: list[TeacherSubmissionStep] = []
    # Drawings the extractor couldn't tie to a problem — shown under
    # Other work for the same reason the steps are: the grader is told
    # about them, so the teacher must be too.
    other_drawings: list[TeacherSubmissionDrawing] = []
    # False when this submission was extracted before drawings were
    # inventoried at all — then "no drawing recorded" means "not read",
    # not "not drawn".
    drawings_inventoried: bool = False
    # How sure the reader was it read this page correctly (0-1), and
    # whether the STUDENT ever signed off on that reading. Both are shown
    # to the teacher: a transcript nobody has vouched for, or one the
    # reader itself was unsure of, is exactly the one to check against the
    # photo before approving. Null on rows from before this shipped.
    extraction_confidence: float | None = None
    extraction_confirmed_at: datetime | None = None
    extraction_flagged_at: datetime | None = None
    # What the student said was wrong when they flagged the reading
    # (optional, short). Null when they left it blank or flagged before
    # notes existed.
    extraction_flag_note: str | None = None
    # How many lines the student corrected on the confirm screen — the
    # rows marked `edited` below. Lets the flagged callout say "they
    # fixed 2 lines first" without the client re-counting every bucket.
    extraction_edit_count: int = 0
    # Set when the student flagged this turn-in's first reading and
    # replaced their photos for a fresh one. Everything above describes
    # the live turn-in; the ones it replaced — by a retake, or a reopen —
    # are `attempts`, oldest first.
    retaken_at: datetime | None = None
    attempts: list[TeacherSubmissionAttempt] = []
    # The teacher reopened this homework for the student after they
    # turned it in, and they haven't turned it in again yet: they may, by
    # `due_at` (their personal date). The grade above stands until then.
    reopened_at: datetime | None = None
    # Current grading state. None when the teacher hasn't touched this
    # submission yet. `breakdown` + `final_score` are teacher-draft
    # until `grade_published_at` is set, at which point the student
    # sees them.
    breakdown: list[dict[str, Any]] | None
    # Raw AI grader output with per-problem reasoning. None if AI
    # grading hasn't run or is disabled. The frontend uses this to
    # show "AI" badges and reasoning tooltips on pre-filled grades.
    ai_breakdown: list[dict[str, Any]] | None
    final_score: float | None
    teacher_notes: str | None
    grade_published_at: datetime | None
    # True when this submission has been published AND the teacher has
    # edited the grade since. The live breakdown/final_score above are
    # the draft; students still see the published_* snapshot.
    grade_dirty: bool
    # Non-score grading disposition. "skipped_unreadable" means the photo
    # was too low-confidence to auto-grade and the teacher must grade
    # manually. Null on the normal path (a real grade lives on breakdown).
    ai_grading_status: str | None = None
    # When the teacher stands behind this grade — the explicit Approve
    # click on an AI grade, or a hand grade with every problem scored
    # (auto-stamped in grade_submission). Null = an AI-suggested grade
    # not yet approved, or a partial hand grade. Drives the review-state marker + the
    # publish dialog's trust disclosure.
    reviewed_at: datetime | None = None


class TeacherAttemptFiles(BaseModel):
    files: list[SubmissionFileOut]
