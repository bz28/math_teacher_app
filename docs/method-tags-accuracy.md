# Question method tags: how accurate the tagger is

A question's method tags (`api/core/method_requirements.py`) say how it restricts the way it must be answered. The grader checks each tag, and the class prices a broken one. This page records how well the taggers find the tags, how that was measured, and what is still unmeasured.

## The four types

| type | means | examples | not this |
|---|---|---|---|
| `no_solving` | decide without working it out | "without solving", "without graphing", "do not solve", "by inspection" | "without a calculator" (no calculator tag) |
| `required_method` | a specific method, technique, theorem or tool; the phrase is the question's own wording | "by elimination", "using slopes", "apply the quadratic formula", "algebraically", "using SAS" | graphing (that is `requires_drawing`), "any method", "which method applies?", "using your value of x", "using interval notation", "cut by a transversal" |
| `exact_form` | the answer must be in a stated exact or simplified form | "exact value", "evaluate exactly", "simplest radical form", "in terms of π", "do not round" | "Simplify: …" as the whole task, "exactly one" |
| `show_prove` | establish a result or support the answer with reasoning | "prove", "two-column proof", "show that", "verify", "justify your answer" | "explain" alone, "show all work", "can they be proved congruent?" |

A waived, optional or hinted instruction is not a restriction ("you do not need to justify", "(optional)", "Hint: use SAS"). The full labeling guide is the classifier prompt, `api/core/prompts/method_requirements_classify.v1.txt`.

## How it was measured (Dec 2026, no API spend)

- **Prod bank, 321 questions.** Two independent agent labelers applied the definitions. Gold is where they agree: 1279 of 1284 type decisions (99.6%). The 5 disagreements are listed below for a person to settle; they are left out of the scores. The questions and labels stay out of the repo.
- **Held-out set A, 120 questions** (`tests/data/method_tags_heldout_a.json`). Written and labeled by an agent from the definitions alone, using varied wording. The keyword net was tuned on it once.
- **Held-out set B, 150 questions** (`tests/data/method_tags_heldout_b.json`). Written the same way after tuning, and **never tuned on**, so its numbers are the honest ones for the net.

Reproduce at $0: `python -m scripts.eval_method_tags --set tests/data/method_tags_heldout_b.json` (and `--questions/--labels` for the prod export). `--ai-passes N` adds the paid Haiku passes.

## Results

### Haiku and the stored tags (paid, Ben-approved, Dec 17 2026)

Three passes of the classifier call over all 591 labeled questions (321 prod + 120 held-out A + 150 held-out B), then one confirmation pass of the fixed prompt. Every call answered (0 failures).

| set | tagger | precision | recall | target |
|---|---|---|---|---|
| all 591 | **stored (keyword ∪ Haiku, definitions checked)** | **99.4%** | **99.4%** | P ≥ 90%, R ≥ 98% |
| prod 321 | stored | 98.6% | 98.6% | |
| held-out A | stored | 100% | 100% | |
| held-out B | stored | 100% | 100% | |
| all 591 | Haiku alone, first prompt | 87.2% | 89.6% | R ≥ 95% (missed) |
| all 591 | Haiku alone, fixed prompt | — | **≈ 96.6%** (est., see below) | R ≥ 95% |
| all 591 | keyword net | 99.4% | 90.2% | |
| 241 confirmation calls | stored, with the **fixed (shipped) prompt** | 99.4% | 99.4% | |

- **Run-to-run flips:** 0 of 2,364 type decisions changed across the three passes (0.00%; target ≤ 2%). The three passes returned byte-identical results: the call runs at temperature 0, so this shows determinism, not robustness to rewording.
- **Phrase capture** (`required_method`, Haiku's phrase is the question's own words and matches gold): 105/108 with the first prompt, 51/52 with the fixed one.
- All numbers here are scored against the gold labels as updated for Ben's Dec 17 decisions (below), from the stored Haiku outputs, with no new API calls.

**What missed, and the fixes** (root causes, not looser targets):
- **Stored precision was 87.8% before the fix.** Haiku tagged what the prompt excludes: "Explain your reasoning" as show_prove, "Write a two-column proof" or "by graphing" as a method, "using interval notation" or "as a fraction" as a form, "by SSS, SAS, or neither" (asking which). The fix is deterministic. Haiku's phrase is the question's own words, so `ai_tag_holds` checks each AI tag against the same definitions before it is stored, and a tag sitting in a hint, waiver or optional sentence is dropped too. Stored precision went 87.8% → 99.4%. The check drops just three AI tags of a gold type whose own words don't state it ("Explain", "Write a complete two-column proof"), and keeps an exact form stated through format words ("do not round", "not a decimal approximation").
- **Haiku-alone recall 90.4%.** Haiku stopped at the first restriction. It missed a "Justify your answer" in part (c), and the second tag of "Use coordinate geometry to prove that …". The prompt now says to read every part and that one sentence can carry two tags, with examples.
  - **Confirmation pass (241 calls):** the fixed prompt ran over every question with a missed tag (33) and a seeded random sample of 208 of the rest. It found 25 of the 34 missed tags, with 0 new misses on the sample.
  - **Estimate for all 591:** (319 + 25) / 356 = **≈ 96.6%**. This assumes the 350 unsampled questions behave like the 208 sampled ones.
  - The fixed prompt's flip rate was not re-measured (one pass, cap reached). It also tags more wrongly on its own: Haiku-alone false tags went from 14 to 20 on the sample. The check absorbs them; stored tags on all 241 confirmation calls are 99.4% / 99.4%.
- **Caveats:** the stored-tag rows for all 591 use the first prompt's tags, run through today's check; the shipped prompt was measured only on the 241 confirmation calls. The check's word lists were written against all 591 labeled questions, held-out B included, so held-out B's stored 100% is not a held-out number.
- A cold review of the check found seven more cases, all fixed and pinned in `tests/test_method_requirements_source.py`:
  - "using interval notation" / "in slope-intercept form" kept as a method;
  - "Show algebraically that …" dropped;
  - a waiver swallowing a later "and justify";
  - "Is it possible to prove …?" kept;
  - "explain why … is not a proof" kept;
  - "(a) Simplify: …" kept as a form.
- **Stored recall:** four misses were wording the keyword net should hold generically, now pinned in its unit corpus: "Give a convincing argument", "Back up your answer with reasoning", "Determine whether … using the 1.5 × IQR rule" (a decimal ended the sentence), and "Use a counterexample". Fixing them on held-out B taints it slightly as a measure; it was used for tuning once more.

**Spend (from the run's own call log):**

| run | calls logged | cost |
|---|---|---|
| pass 1 | 591 | $1.1576 |
| pass 2 | 591 | $1.1576 |
| pass 3 | 591 | $1.1576 |
| fixed-prompt confirmation | 240 of 241 | $0.5089 |
| **total** | | **$3.98** (cap $4.00) |

The projected cost was computed and checked against the cap before each pass. A separate Chapter 7 pass earlier cost $0.022, logged for 12 of 13 calls.

### The keyword net alone ($0)

| set | precision | recall | required_method phrase capture |
|---|---|---|---|
| prod 321 (tuned on) | 98.6% | 98.6% | 48/50 |
| held-out A (tuned on) | 100% | 93.5% | 30/30 |
| held-out B | **100%** | **76.9%** | |

How it got there: four cold-review rounds found false positives the sets didn't contain:
- "modeled by the function …";
- story wording ("earns money by mowing lawns", "the results show that 30% walk");
- negated methods;
- the question's own data ("use the box plot", "the given ratio");
- a narrated method ("Maya solved it using …");
- a free choice;
- "costs exactly $5";
- questions put to the student.

The net was rebuilt around one rule rather than more exceptions. A restriction counts only when the student is told to follow it. A "use …" object counts only when its head noun is the *kind* of thing a method is (theorem, formula, rule, identity, property, law, postulate, definition, …) or a short acronym like SAS; there is no list of method names. "exact"/"exactly" counts only on an answer. It runs in linear time: 128k characters in under 0.4 s.

The net is precision-first on purpose. The stored tags are a union, so the AI can never undo a false keyword tag. The net's misses are what the AI call is for.

## Confirmed definitions (Ben, Dec 17 2026)

Each is pinned by tests in the keyword net (`tests/test_method_requirements.py`) and in the AI-tag check (`tests/test_method_requirements_source.py`), and stated in the prompt.

1. "Explain" alone is not `show_prove`.
2. "Simplify: …" as the whole task is not `exact_form`.
3. An answer-format instruction ("write your answer as a fraction", "round to the nearest tenth", "in the form c·xⁿ") is not `exact_form`.
4. A hint never requires a method, with or without parentheses.
5. Checking an answer is `show_prove`, never `required_method`: "check your answer by substituting", "solve, then verify", "check for extraneous solutions".
6. "Find the exact amount" (money) is not `exact_form`.
7. Only what the written or photographed work can show is ever a method. A physical tool or an unobservable condition ("compass and straightedge", "calculator", "protractor", "mentally", "in your head", "with a partner", a time limit) is never `required_method`. A construction problem is still graded on its described steps by the normal grader.

Labels changed to match:

| question | change | ruling |
|---|---|---|
| prod d24f0605 | labeler B's `required_method` "use a compass and straightedge" removed (the disagreement is resolved) | 7 |
| prod d58f28e3 | `show_prove` "check all solutions" added | 5 |
| held-out A h082 | `exact_form` "leave your answer as a fraction" removed | 3 |
| held-out A h068 | `show_prove` "Check for extraneous solutions" added | 5 |
| held-out B k100 | `show_prove` "check for extraneous solutions" added | 5 |
| held-out B k135 | `required_method` "by substitution" removed (confirming by substitution is the check) | 5 |

## Open questions for a person

Labeler disagreements on prod still unresolved (all about `required_method`; d24f0605 was resolved by ruling 7):

| question | labeler A | labeler B |
|---|---|---|
| 600a488c | none | "State the reference angle" |
| 9c2dc3c8 | "Set up and solve the system of equations" | none |
| 98cb2a48 | none | "by SSS" |
| a3834dae (Chapter 7 Quiz P6) | "Write and solve a system of three equations in three variables" | none |
