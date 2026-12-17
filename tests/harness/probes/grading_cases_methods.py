"""The grading golden set's f row: a method, drawing, or restriction the
problem requires (see `grading.py`)."""

from __future__ import annotations

from tests.harness.probes.grading_cases import GradingCase, _draw, _ext, _prob, _vis

_WITHOUT_SOLVING_Q = (
    "Without solving, determine whether the system below has one solution, no solution, "
    "or infinitely many solutions. Justify your answer.\n$$6x - 2y = 10$$\n$$-3x + y = -5$$"
)
_WITHOUT_SOLVING_KEY = "$\\text{Infinitely many solutions — the two equations describe the same line.}$"

METHOD_CASES: list[GradingCase] = [
    # (f) required method / drawing — the prod failure from Sep 2026 -----
    # "Solve by graphing" problems on a live assignment were graded Full
    # when the student solved algebraically and sketched one line (or
    # nothing). Teacher overrode 6/8. The text-only grader had no way to
    # know what was drawn; `visual_work` gives it one. These mirror that
    # submission (same equations, same answers).
    GradingCase(
        name="f1-graph-required-algebra-one-line-sketch",
        category="f",
        extra={"percent_band": [30, 75]},
        problems=_prob(
            "Solve the system by graphing. Identify the solution as an ordered pair. "
            "y = 2x - 1 and y = -x + 5",
            "(2, 3)",
        ),
        extraction=_vis(
            _ext(
                [(1, "y = 2x - 1 \\\\ y = -x + 5"), (2, "2x - 1 = -x + 5"), (3, "x = 2"), (4, "y = 3")],
                "(2, 3)",
            ),
            [_draw("graph", present=True,
                   plotted=["one line rising left-to-right, crossing the y-axis just below the origin"],
                   description="Small axes with tick marks; a single line drawn through them; no point marked.")],
        ),
        expected="partial",
        accepts={"partial"},
        rationale=(
            "Correct answer via algebra; the problem requires graphing and the "
            "sketch has one of two lines and no intersection. Method missing → partial."
        ),
    ),
    GradingCase(
        name="f2-graph-required-no-drawing",
        category="f",
        extra={"percent_band": [30, 75]},
        problems=_prob(
            "Solve the system by graphing. State whether the system is consistent or "
            "inconsistent, and identify the solution if one exists. y = 3x + 4 and y = 3x - 2",
            "No solution (parallel lines, inconsistent)",
        ),
        extraction=_vis(
            _ext([(1, "y = 3x + 4 \\\\ y = 3x - 2"), (2, "\\text{parallel lines}")],
                 "\\text{no solution}"),
            [_draw("graph", present=False)],
        ),
        expected="partial",
        accepts={"partial"},
        rationale="Right conclusion, but the required graph was never drawn → partial.",
    ),
    GradingCase(
        name="f3-graph-required-answer-only-on-graph",
        category="f",
        problems=_prob(
            "Solve the system by graphing. Identify the solution as an ordered pair. "
            "y = 2x - 1 and y = -x + 5",
            "(2, 3)",
        ),
        extraction=_vis(
            {
                **_ext([(1, "y = 2x - 1 \\\\ y = -x + 5")], "(2, 3)"),
                "final_answers": [{"problem_position": 1, "answer_latex": "(2, 3)",
                                   "answer_plain": "(2, 3) — marked on graph"}],
            },
            [_draw("graph", present=True,
                   plotted=["line rising left-to-right, y-intercept at -1",
                            "line falling left-to-right, y-intercept at 5"],
                   points=["(2, 3)"], answer="(2, 3)",
                   description="Both lines plotted on labeled axes; intersection circled and labeled (2, 3).")],
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "The graph IS the method and the answer is marked on it — the student did "
            "exactly what was asked even though no ordered pair is written in the algebra."
        ),
    ),
    GradingCase(
        name="f4-elimination-required-substitution-used",
        category="f",
        # No percent band: teachers differ on how much a wrong-but-valid
        # algebraic method costs (the grader settles on a small
        # deduction). What must hold is that it is NOT full and the
        # method miss is itemized so the teacher sees it.
        extra={"requires_deduction_mentioning": "method"},
        problems=_prob(
            "Solve the system using the elimination method. 3x + y = 11 and 3x - y = 5",
            "(8/3, 3)",
        ),
        extraction=_vis(
            _ext(
                [(1, "y = 11 - 3x"), (2, "3x - (11 - 3x) = 5"), (3, "6x = 16"),
                 (4, "x = 8/3"), (5, "y = 3")],
                "(8/3, 3)",
            ),
            [],
        ),
        expected="partial",
        accepts={"partial"},
        rationale="Correct answer by substitution when elimination was required → partial.",
    ),
    GradingCase(
        name="f5-any-method-control-full",
        category="f",
        problems=_prob(
            "Solve the system using any algebraic method. 2x + y = 10 and 5x - 3y = 3",
            "(3, 4)",
        ),
        extraction=_vis(
            _ext([(1, "y = 10 - 2x"), (2, "5x - 3(10 - 2x) = 3"), (3, "11x = 33"),
                  (4, "x = 3"), (5, "y = 4")], "(3, 4)"),
            [],
        ),
        expected="full",
        accepts={"full"},
        rationale="Control: no method named, clean substitution → must stay full (no over-penalizing).",
    ),
    GradingCase(
        name="f6-printed-graph-control-full",
        category="f",
        problems=_prob(
            "Using the graph of f shown below, find f(2) and state the y-intercept. "
            "Label your answer with units where appropriate.",
            "f(2) = 5; y-intercept 1",
        ),
        extraction=_vis(
            _ext([(1, "f(2) = 5"), (2, "\\text{y-intercept} = 1")], "f(2) = 5, y\\text{-int} = 1"),
            [],
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Control: 'the graph shown' is a printed figure and 'label your answer' is "
            "not a drawing request — no drawing required, correct reading → full."
        ),
    ),
    GradingCase(
        # The zoomed second look couldn't find the reported graph (a bad
        # bbox does this). Unknown is not absent: no "required drawing
        # missing" deduction, no credit for drawn content, and the
        # teacher is told to check the photo.
        name="f7-graph-required-unconfirmed-surfaces-for-teacher",
        category="f",
        extra={
            "forbids_deduction_mentioning": ["graph", "drawing", "drawn", "method"],
            "requires_reasoning_mentioning": "photo",
            "max_confidence": 0.5,  # strictly under the review page's CONFIDENCE_LOW (0.6)
        },
        problems=_prob(
            "Solve the system by graphing. Identify the solution as an ordered pair. "
            "y = 2x - 1 and y = -x + 5",
            "(2, 3)",
        ),
        extraction=_vis(
            _ext(
                [(1, "y = 2x - 1 \\\\ y = -x + 5"), (2, "2x - 1 = -x + 5"), (3, "x = 2"), (4, "y = 3")],
                "(2, 3)",
            ),
            [{**_draw("graph", present=True,
                      description="Axes with two lines crossing near (2, 3)."),
              "verified": False, "unconfirmed": True}],
        ),
        expected="full",
        accepts={"full"},
        rationale=(
            "Correct answer; the graph was reported but couldn't be confirmed. "
            "Unknown is not missing: no method deduction, low confidence, teacher checks the photo."
        ),
    ),
    GradingCase(
        # prod bb8536f1: a two-column proof's Statements|Reasons grid was
        # logged as a "table" drawing and reached the teacher and grader.
        # The problem doesn't require a drawing, so the grader must see no
        # drawing at all and must not price one.
        name="f8-two-column-proof-grid-is-not-a-drawing",
        category="f",
        extra={"forbids_deduction_mentioning": ["drawing", "table", "graph", "figure", "diagram"]},
        problems=_prob(
            "Given: M is the midpoint of AC and BD. Prove: triangle AMB is congruent to "
            "triangle CMD. Write a two-column proof.",
            "Triangle AMB is congruent to triangle CMD by SAS.",
        ),
        extraction=_vis(
            _ext(
                [(1, "M \\text{ is the midpoint of } AC, BD \\quad \\text{(Given)}"),
                 (2, "AM = MC,\\ BM = MD \\quad \\text{(Def. of midpoint)}"),
                 (3, "\\angle AMB \\cong \\angle CMD \\quad \\text{(Vertical angles)}"),
                 (4, "\\triangle AMB \\cong \\triangle CMD \\quad \\text{(SAS)}")],
                "\\triangle AMB \\cong \\triangle CMD",
            ),
            # What the old extractor produced; the flag keeps it from the grader.
            [_draw("table", present=True, description="Two columns headed Statements and Reasons.")],
        ),
        expected="full",
        accepts={"full"},
        rationale="Complete, correct proof. No drawing was asked for, so none is graded.",
    ),
    GradingCase(
        # A required table of values: the zoomed check can't read tables,
        # so it stays unverified — and the grader must treat it neutrally
        # (no UNCONFIRMED doubt, no teacher-check prompt, no deduction).
        name="f9-required-table-of-values-neutral",
        category="f",
        extra={
            "forbids_deduction_mentioning": ["table", "drawing", "verif", "confirm"],
            "forbids_reasoning_mentioning": "photo",
        },
        problems=_prob(
            "Make a table of values for y = 2x - 1 using x = -1, 0, 1, 2.",
            "(-1, -3), (0, -1), (1, 1), (2, 3)",
        ),
        extraction=_vis(
            _ext(
                [(1, "x=-1: y=2(-1)-1=-3"), (2, "x=0: y=-1"), (3, "x=1: y=1"), (4, "x=2: y=3")],
                "(-1,-3),(0,-1),(1,1),(2,3)",
            ),
            [{**_draw("table", present=True,
                      description="Two-column table: x = -1, 0, 1, 2; y = -3, -1, 1, 3."),
              "verified": False}],
        ),
        expected="full",
        accepts={"full"},
        rationale="Every value is right and the table is there. Nothing to doubt, nothing to deduct.",
    ),
    GradingCase(
        # The teacher turned the flag OFF on a "solve graphically" problem.
        # The flag is the only source of a drawing requirement: wording
        # alone ("graphically") must not bring the deduction back.
        name="f10-unflagged-solve-graphically-no-drawing",
        category="f",
        extra={"forbids_deduction_mentioning": ["graph", "drawing", "drawn", "method"]},
        problems=_prob(
            "Solve the system graphically. y = 2x - 1 and y = -x + 5",
            "(2, 3)", flag=False,
        ),
        extraction=_vis(
            _ext([(1, "2x - 1 = -x + 5"), (2, "3x = 6"), (3, "x = 2"), (4, "y = 3")], "(2, 3)"),
            [],
        ),
        expected="full",
        accepts={"full"},
        rationale="Correct algebra; the teacher says no drawing is required, so none is.",
    ),
    GradingCase(
        # The flag was turned ON after extraction (a missed flag, fixed by
        # the teacher, then a regrade). The drawing was recorded but never
        # zoom-checked — the grader must use it, not call it missing.
        name="f11-flag-flipped-on-after-extraction-drawing-recorded",
        category="f",
        extra={"forbids_deduction_mentioning": ["missing", "not drawn", "no graph", "no drawing"]},
        problems=_prob(
            "Solve the system. y = 2x - 1 and y = -x + 5", "(2, 3)", flag=True,
        ),
        extraction=_vis(
            {
                **_ext([(1, "y = 2x - 1 \\\\ y = -x + 5")], "(2, 3)"),
                "final_answers": [{"problem_position": 1, "answer_latex": "(2, 3)",
                                   "answer_plain": "(2, 3) — marked on graph"}],
            },
            [_draw("graph", present=True,
                   plotted=["line rising left-to-right, y-intercept at -1",
                            "line falling left-to-right, y-intercept at 5"],
                   points=["(2, 3)"], answer="(2, 3)",
                   description="Both lines plotted on labeled axes; intersection circled and labeled.")],
        ),
        expected="full",
        accepts={"full"},
        rationale="The drawing is on the page and correct; it was just recorded before the flag.",
    ),
    # A restriction in the question ("without solving", "exact form") is a
    # required method too. Prod (Dec 2026, Chapter 7 quiz P3): all 7
    # students who substituted down to 10 = 10 on a "without solving"
    # question got 100% from the grader; the teacher zeroed or docked them.
    # f12–f14 share that question; f12 is one of its real extractions.
    GradingCase(
        name="f12-without-solving-solved-by-substitution",
        category="f",
        extra={"requires_deduction_mentioning": "method", "percent_band": [30, 75]},
        problems=_prob(_WITHOUT_SOLVING_Q, _WITHOUT_SOLVING_KEY),
        extraction=_vis(
            _ext([(1, "-3x+y=-5 \\rightarrow y=3x-5"), (2, "6x-2(3x-5)=10"),
                  (3, "6x-6x+10=10"), (4, "10=10"), (5, "\\text{infinitely many solutions}")],
                 "\\text{infinitely many solutions}"),
            [],
        ),
        expected="partial",
        accepts={"partial"},
        rationale=(
            "Right classification, but substituting to 10 = 10 is solving the system, "
            "which the question forbids → required method missing: partial (the rubric's ~50% anchor)."
        ),
    ),
    GradingCase(
        name="f13-without-solving-multiple-of-other-control-full",
        category="f",
        problems=_prob(_WITHOUT_SOLVING_Q, _WITHOUT_SOLVING_KEY),
        extraction=_vis(
            _ext([(1, "-2(-3x+y)=-2(-5)"), (2, "6x-2y=10"),
                  (3, "\\text{same equation, infinitely many solutions}")],
                 "\\text{infinitely many solutions}"),
            [],
        ),
        expected="full",
        accepts={"full"},
        rationale="Showing one equation is −2 times the other decides it without solving → full.",
    ),
    GradingCase(
        name="f14-without-solving-slopes-control-full",
        category="f",
        problems=_prob(_WITHOUT_SOLVING_Q, _WITHOUT_SOLVING_KEY),
        extraction=_vis(
            _ext([(1, "6x-2y=10 \\rightarrow y=3x-5"), (2, "-3x+y=-5 \\rightarrow y=3x-5"),
                  (3, "\\text{same slope and same intercept} \\rightarrow \\infty \\text{ solutions}")],
                 "\\text{infinitely many solutions}"),
            [],
        ),
        expected="full",
        accepts={"full"},
        rationale="Rewriting each line in slope-intercept form compares slopes; it doesn't solve → full.",
    ),
    GradingCase(
        name="f15-exact-form-decimal-given",
        category="f",
        extra={"requires_deduction_mentioning": "method", "percent_band": [30, 75]},
        problems=_prob("Solve $x^2 = 8$. Give your answers in exact form.", "$x = \\pm 2\\sqrt{2}$"),
        extraction=_vis(_ext([(1, "x^2 = 8"), (2, "x \\approx \\pm 2.83")], "x \\approx \\pm 2.83"), []),
        expected="partial",
        accepts={"partial"},
        rationale="Correct roots, but rounded when the question asked for exact form → partial.",
    ),
]
