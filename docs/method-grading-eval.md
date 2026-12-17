# Grading method tags: judgment eval

How well the grader judges whether work followed a question's method tags (`api/core/grading_methods.py`), measured offline on real stored inputs. Nothing was written to prod and no published grade moved.

## Chapter 7 Quiz, P3 (Dec 2026)

Teacher report 197fb723. P3: *"Without solving, determine whether the system 6x − 2y = 10, −3x + y = −5 has one solution, no solution, or infinitely many solutions. Justify your answer."* Tags: `no_solving` ("Without solving") and `show_prove` ("Justify your answer"), from the keyword net plus one Haiku pass.

**Method.**
- **Inputs:** the 34 stored AI-grading calls for the quiz (prod `llm_calls` / `llm_payloads`, read-only). The 35th submission was never AI-graded.
- **User message:** each student's stored message, byte for byte.
- **System prompt:** the stored one, with its `grading_system@v1` text swapped for the current one. The problem block was rebuilt by the app's own `_build_system_prompt`; without tags, it equals the stored block for all 34.
- **Grading:** with tags, through the real `call_claude_json` on Opus, then priced by the app's `_build_breakdown` at the default class settings (cap 50%, deduct 25%).
- **Ground truth:** an agent labeled each student's P3 method from the extracted work, with no API calls.

| P3 work | n | judged | P3 after pricing | before (v1 AI) | teacher's final |
|---|---|---|---|---|---|
| substitution carried to 10 = 10 | 6 | not followed 6/6 | 50% each | 100% each | 0, 0, 0, 80, 100, 100 |
| claims "would solve out to 10 = 10", no work | 1 | not followed | 50% | 100% | 100% |
| one equation a multiple of the other | 18 | followed 18/18 | 100% for 15; 85, 60, 30 | 100% for 15; 87.5, 62.5, 37.5 | same as v1 but 80 for one |
| slopes / slope-intercept | 7 | followed 7/7 | | | |
| of which a sign error in a slope or intercept | 4 | followed 4/4 | 80, 40, 85, 80 | 62.5–87.5 | 0, 0, 87.5, 0 |
| answer only | 1 | unclear (flagged for the teacher) | 50% | 50% | 50% |
| a sentence only, no work | 1 | followed | 100% | 100% | 100% |

Against the targets set before the run:

| target | result |
|---|---|
| substitution submissions judged not followed (8/8; 7 were AI-graded) | **7/7** |
| structural work judged followed (0 false breaks): multiple-of-the-other 18, slopes 7, a structural sentence 1 | **0/26** false breaks |
| slope sign-error papers still followed | **4/4** |
| false "broken" ≤ 2% across tagged homework with teacher finals | not measured (needs the full judgment eval) |
| missed breaks ≤ 5% | not measured |
| answer flip between 2 runs ≤ 3% | not measured (one run) |

Every substitution paper now gets the same score, with an itemized "Method not followed — without solving" line the teacher sees and can override. Before this change, the AI gave all of them 100% and the teacher's finals ranged from 0 to 100.

**Seen, not changed.** Three sign-error papers concluded "one solution". The teacher gave each 0; the grader gave 40–80 for a structural argument with a wrong conclusion. That is the grader's partial-credit judgment of a wrong answer, separate from the restriction.

**Cost:** $3.67 logged for 33 of the 34 Opus calls (≈ $3.78 in total).

## Not run (approval needed)

| eval | what it adds | est. cost |
|---|---|---|
| 2 runs over the ~163 AI-graded submissions on homework with tagged problems, against teacher-reviewed finals | false-broken and missed-break rates, answer flips | ~$32 |
| second run of the 34 Chapter 7 inputs only | answer flips on P3 (the near-free determinism check) | ~$3.70 |

## Tagging accuracy (paid, Ben-approved, Dec 17 2026)

Grading a restriction needs the question to carry it, so the tagger was measured too. Full tables are in `docs/method-tags-accuracy.md`. Three Haiku passes and one confirmation pass ran over 591 labeled questions: 321 prod plus 270 held-out.

| measure | result | target |
|---|---|---|
| stored tags (keyword ∪ Haiku, definitions checked): precision / recall | 99.4% / 99.4% (also 99.4% / 99.4% with the shipped prompt, 241 calls) | ≥ 90% / ≥ 98% |
| Haiku alone, recall | 89.6% with the first prompt; ≈ 96.6% with the fixed prompt (estimated from a confirmation pass) | ≥ 95% |
| run-to-run tag flips (3 passes) | 0.00% (temperature 0: identical results) | ≤ 2% |
| required_method phrase capture (Haiku) | 105/108; 51/52 with the fixed prompt | |
| spend | $3.98 of the $4.00 cap | |

Scored against the gold labels as updated for Ben's Dec 17 decisions. Checking an answer counts as `show_prove`; an exact amount of money isn't a form; a tool or a condition the work can't show (a compass, a calculator, "mentally") is never a method. The scores come from the stored Haiku outputs, with no new calls.

## Decisions applied to grading (Ben, Dec 17 2026)

- **The cap covers the whole problem.** On a graph problem graded in two parts, the cap applies once the drawing and the written work are combined: a 50% cap is 50% of all the problem's points. It used to cap only the written part and add the drawing's points on top.
- **No double penalty, structurally.** In the grading schema for tagged homework, every deduction must say which listed requirement it is about (`method_tag`). Code takes back any grader deduction that cites a tag before applying the class's own cost, so for a broken tag the class cost replaces the grader's. Residual risk: a grader deduction about the restriction that cites no tag isn't recognized. The prompt forbids one, and none of the 7 Chapter 7 papers judged "not followed" showed one: each scored exactly the cap.
- **"Unclear", or a missing answer from the grader, never costs.** It only flags the problem for review, and a grader deduction citing the tag is still taken back.

