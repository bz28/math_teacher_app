"""Screenshot the question-generation forms around the Answers row:
the homework page's "Generate more" modal and the New-homework wizard's
problems step, at desktop and phone widths, plus Customize opened.

Standalone (not a durable test). Drives an already-running LOCAL stack
(web WEB_BASE, API behind it, same database as DATABASE_URL):

    WEB_BASE=http://localhost:3123 .venv/bin/python -m scripts.capture_answers_row after

The argument labels the files (before / after), so the same script shoots
main and the branch. No AI calls: it opens forms and never submits them.
Writes docs/design/answers-row-<label>-*.png.

"after" also checks the branch's behavior and exits 1 on a failure: the
chips are a keyboard radio group, "More forms" hands focus to the first
revealed chip, the Generate modal still loads the saved settings, and the
New-homework wizard keeps the teacher's current choices across Back /
Continue and the Generate / From bank tabs (each remounts the controls).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import text

from api.database import get_session_factory
from scripts.seed_review_screens import WEB_BASE, seed
from tests.harness.browser import HarnessBrowser

OUT_DIR = Path(__file__).resolve().parents[1] / "docs" / "design"
SIZES = {"desktop": (1440, 1000), "phone": (390, 844)}


async def _draft_homework(assignment_id: str) -> None:
    """The seeded homework is published; "Generate more" lives on drafts."""
    async with get_session_factory()() as s:
        await s.execute(text("update assignments set status='draft' where id=:i"), {"i": assignment_id})
        await s.execute(text("delete from assignment_sections where assignment_id=:i"), {"i": assignment_id})
        await s.commit()


async def _shoot(page, name: str) -> None:
    out = OUT_DIR / name
    await page.screenshot(path=str(out), full_page=False)
    print(f"  -> {out}")


SAVED = '{"answer_form": "decimal_2", "difficulty": "hard", "format": "mcq"}'


async def _checked(scope) -> str | None:
    """The label of the checked Answers radio, if any."""
    radio = scope.locator('[role=radio][aria-checked="true"]')
    return (await radio.first.inner_text()).strip() if await radio.count() else None


def _check(fails: list[str], ok: bool, what: str) -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {what}")
    if not ok:
        fails.append(what)


async def _scroll_into_view(page, text_: str) -> None:
    loc = page.get_by_text(text_, exact=True).first
    if await loc.count():
        await loc.scroll_into_view_if_needed()
        await page.wait_for_timeout(300)


async def main(label: str) -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    w = await seed()
    await _draft_homework(w["assignment_id"])
    hw = f"/school/teacher/courses/{w['course_id']}/homework/{w['assignment_id']}"
    course = f"/school/teacher/courses/{w['course_id']}"
    errors: list[str] = []
    fails: list[str] = []

    async with HarnessBrowser(WEB_BASE) as browser:
        async with browser.authed_page(w["access"], w["refresh"]) as page:
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            # A clean slate: no remembered generation params.
            await page.goto(f"{WEB_BASE}{hw}", wait_until="networkidle", timeout=90000)
            await page.evaluate("localStorage.removeItem('veradic.generationParams')")

            for size, (wd, ht) in SIZES.items():
                await page.set_viewport_size({"width": wd, "height": ht})
                await page.goto(f"{WEB_BASE}{hw}", wait_until="networkidle", timeout=90000)
                await page.wait_for_timeout(1500)
                await page.get_by_role("button", name="Generate more").first.click()
                await page.wait_for_timeout(1000)
                form = page.locator("form")
                unit = form.get_by_role("button", name="Linear Equations").first
                if await unit.count():
                    await unit.click()
                    await page.wait_for_timeout(600)
                whole = form.get_by_role("radio" if label == "after" else "button", name="Whole numbers", exact=True)
                if await whole.count():
                    await whole.click()
                    await page.wait_for_timeout(300)
                await _scroll_into_view(page, "How many?")
                await _shoot(page, f"answers-row-{label}-generate-{size}.png")

                if size == "desktop":
                    if label == "after":
                        # Keyboard: Tab lands on the checked chip (one stop),
                        # ArrowRight moves on and selects.
                        await form.get_by_role("radio", name="Whole numbers").focus()
                        await page.keyboard.press("ArrowRight")
                        await page.wait_for_timeout(300)
                        focused = await page.evaluate("document.activeElement.textContent")
                        _check(
                            fails,
                            focused == "Exact" and await _checked(form) == "Exact",
                            "ArrowRight moves focus to Exact and selects it",
                        )
                        stops = await form.locator('[role=radio][tabindex="0"]').count()
                        _check(fails, stops == 1, f"one Tab stop in the group (got {stops})")
                        await _shoot(page, f"answers-row-{label}-generate-focus.png")
                    more = form.get_by_role("button", name="More forms")
                    if await more.count():
                        await more.click()
                        await page.wait_for_timeout(400)
                        if label == "after":
                            focused = await page.evaluate("document.activeElement.textContent")
                            _check(
                                fails,
                                focused == "Radical form",
                                f"More forms moves focus to Radical form (got {focused!r})",
                            )
                            toggle = form.get_by_role("button", name="Fewer forms")
                            _check(
                                fails,
                                await toggle.get_attribute("aria-expanded") == "true",
                                "the toggle stays, aria-expanded=true",
                            )
                        await _shoot(page, f"answers-row-{label}-generate-more-open.png")
                    await form.get_by_role("button", name="Customize").first.click()
                    await page.wait_for_timeout(500)
                    await _scroll_into_view(page, "Customize")
                    await _shoot(page, f"answers-row-{label}-customize-open.png")
                    await form.get_by_role("button", name="Customize").first.click()
                    await page.wait_for_timeout(300)
                    await _scroll_into_view(page, "Customize")
                    await _shoot(page, f"answers-row-{label}-customize-closed.png")

                # New homework wizard, problems step.
                await page.goto(f"{WEB_BASE}{course}", wait_until="networkidle", timeout=90000)
                await page.wait_for_timeout(1500)
                await page.get_by_role("button", name="New homework").first.click()
                # Let the wizard finish loading units and sections first, or
                # the title typed below is reset and Continue stays dim.
                await page.wait_for_timeout(2500)
                await page.get_by_placeholder("e.g. Quadratics HW #1").fill("Angle pairs")
                # The course's only unit comes preselected; clicking it would
                # deselect it, so only pick it when Continue says it's needed.
                dialog = page.locator("[role=dialog]")
                cont = dialog.get_by_role("button", name="Continue").last
                if not await cont.is_enabled():
                    await dialog.get_by_role("button", name="Linear Equations").first.click()
                await page.wait_for_timeout(800)
                await cont.click()
                await page.wait_for_timeout(1200)
                await _scroll_into_view(page, "How many problems?")
                await _shoot(page, f"answers-row-{label}-wizard-{size}.png")

            if label == "after":
                await _after_checks(page, hw, course, fails)

    print(f"  console errors: {len(errors)}")
    for e in errors[:5]:
        print(f"    {e}")
    if fails:
        print(f"  {len(fails)} check(s) failed")
        return 1
    return 0


async def _open_wizard_problems(page, course: str) -> None:
    await page.goto(f"{WEB_BASE}{course}", wait_until="networkidle", timeout=90000)
    await page.wait_for_timeout(1500)
    await page.get_by_role("button", name="New homework").first.click()
    await page.wait_for_timeout(2500)
    await page.get_by_placeholder("e.g. Quadratics HW #1").fill("Angle pairs")
    dialog = page.locator("[role=dialog]")
    cont = dialog.get_by_role("button", name="Continue").last
    if not await cont.is_enabled():
        await dialog.get_by_role("button", name="Linear Equations").first.click()
    await page.wait_for_timeout(800)
    await cont.click()
    await page.wait_for_timeout(1200)


async def _after_checks(page, hw: str, course: str, fails: list[str]) -> None:
    await page.set_viewport_size({"width": 1440, "height": 1000})

    # Generate modal still loads what this browser saved.
    await page.goto(f"{WEB_BASE}{hw}", wait_until="networkidle", timeout=90000)
    await page.evaluate(f"localStorage.setItem('veradic.generationParams', '{SAVED}')")
    await page.reload(wait_until="networkidle")
    await page.wait_for_timeout(1500)
    await page.get_by_role("button", name="Generate more").first.click()
    await page.wait_for_timeout(1000)
    form = page.locator("form")
    _check(fails, await _checked(form) == "Decimals (2 sig figs)", "Generate: saved answer form loads")
    await form.get_by_role("button", name="Customize").first.click()
    await page.wait_for_timeout(400)
    diff = await form.locator("#gen-param-difficulty").input_value()
    fmt = await form.locator("#gen-param-format").input_value()
    _check(fails, (diff, fmt) == ("hard", "mcq"), f"Generate: saved Customize loads ({diff}, {fmt})")
    await _scroll_into_view(page, "How many?")
    await _shoot(page, "answers-row-after-generate-hydrated.png")

    # Wizard: the saved choice loads, then the teacher's change survives the
    # remounts (Back / Continue, and the Generate / From bank tabs).
    await _open_wizard_problems(page, course)
    dialog = page.locator("[role=dialog]")
    _check(fails, await _checked(dialog) == "Decimals (2 sig figs)", "Wizard: saved answer form loads")
    await dialog.get_by_role("radio", name="Whole numbers").click()
    await dialog.get_by_role("button", name="Customize").first.click()
    await page.wait_for_timeout(400)
    await dialog.locator("#gen-param-difficulty").select_option("easy")
    await page.wait_for_timeout(300)

    await dialog.get_by_role("button", name="← Back").click()
    await page.wait_for_timeout(1000)
    await dialog.get_by_role("button", name="Continue").last.click()
    await page.wait_for_timeout(1200)
    _check(fails, await _checked(dialog) == "Whole numbers", "Wizard: Back → Continue keeps Whole numbers")

    await dialog.get_by_role("tab", name="From bank").click()
    await page.wait_for_timeout(800)
    await dialog.get_by_role("tab", name="Generate").click()
    await page.wait_for_timeout(800)
    _check(fails, await _checked(dialog) == "Whole numbers", "Wizard: tab switch keeps Whole numbers")
    custom = dialog.get_by_role("button", name="Customize").first
    if await dialog.locator("#gen-param-difficulty").count() == 0:
        await custom.click()
        await page.wait_for_timeout(400)
    diff = await dialog.locator("#gen-param-difficulty").input_value()
    _check(fails, diff == "easy", f"Wizard: remounts keep difficulty Easy (got {diff})")
    await _scroll_into_view(page, "How many problems?")
    await _shoot(page, "answers-row-after-wizard-kept.png")
    await page.evaluate("localStorage.removeItem('veradic.generationParams')")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "after")))
