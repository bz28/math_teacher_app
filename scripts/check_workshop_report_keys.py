"""The report dialog over the Workshop owns the keyboard.

Drives a LOCAL stack (web WEB_BASE, default :3012, and its API on the same
local DB) through both ways the Workshop opens: the review page (inline)
and the homework page's popup. With the report dialog open on top of the
Workshop it presses the Workshop's shortcut keys (x rejects, c toggles
chat, a approves) and Enter on "Send report", then Escape on a reopened
dialog. It asserts the question was neither approved nor rejected, the
Workshop is still open, the report landed, and Escape closed only the
dialog. It also presses Enter on the focused report flag (opens the
report, doesn't approve), again after Escape hands focus back to the flag,
and on the header ✕ (closes the Workshop). Escape with focus on Cancel,
on Send report, and on the page body on the "sent" screen closes only
the dialog. On the review page, a report opened from the sidebar and
cancelled hands focus back to the sidebar button, and Enter there must
not approve. Exits non-zero on any failure; captures
docs/design/workshop-report-dialog-over-popup.png.

    .venv/bin/python -m scripts.check_workshop_report_keys

No AI calls. Revert the guard in workshop-modal.tsx and this fails.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from sqlalchemy import func, select

from api.database import get_session_factory
from api.models.question_bank import QuestionBankItem
from api.models.teacher_report import TeacherReport
from scripts.capture_workshop_report import OUT_DIR, WEB_BASE, seed
from tests.harness.browser import HarnessBrowser


async def _item_status(item_id: uuid.UUID) -> str:
    async with get_session_factory()() as s:
        return (await s.execute(select(QuestionBankItem.status).where(QuestionBankItem.id == item_id))).scalar_one()


async def _reports_for(item_id: uuid.UUID) -> int:
    async with get_session_factory()() as s:
        return int((await s.execute(
            select(func.count()).select_from(TeacherReport).where(TeacherReport.problem_id == item_id)
        )).scalar_one())


async def _drive(page: Any, item_id: uuid.UUID, expected_status: str, label: str, shot: str | None) -> list[str]:
    failures: list[str] = []
    before = await _reports_for(item_id)
    header = page.get_by_role("button", name="Report a problem with this question")
    dialog = page.get_by_role("dialog", name="Report a problem")

    # Enter on the focused flag opens the report; it must not approve.
    await header.focus()
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(700)
    if not await dialog.is_visible():
        failures.append(f"{label}: Enter on the report flag didn't open the report dialog")
        if not await header.is_visible():
            failures.append(f"{label}: Enter on the report flag closed the Workshop")
            return failures
    if (status := await _item_status(item_id)) != expected_status:
        failures.append(f"{label}: Enter on the report flag moved the question {expected_status} -> {status}")
        return failures
    # Escape closes the dialog and hands focus back to the flag; the next
    # Enter must reopen the dialog, not approve.
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(700)
    on_flag = await page.evaluate(
        "() => document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.textContent"
    )
    if "Report a problem" not in (on_flag or ""):
        failures.append(f"{label}: focus didn't return to the flag after Escape (got {on_flag!r})")
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(700)
    if not await dialog.is_visible():
        failures.append(f"{label}: Enter after focus returned to the flag didn't reopen the dialog")
        if not await header.is_visible():
            failures.append(f"{label}: Enter after focus returned to the flag closed the Workshop")
            return failures
    if (status := await _item_status(item_id)) != expected_status:
        failures.append(f"{label}: Enter after focus returned to the flag moved the question "
                        f"{expected_status} -> {status}")
        return failures

    # Escape closes the report dialog only.
    if not await dialog.is_visible():
        await header.click()
    await dialog.wait_for()
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(700)
    if await dialog.is_visible():
        failures.append(f"{label}: Escape didn't close the report dialog")
    if not await page.get_by_label("Close workshop").is_visible():
        failures.append(f"{label}: Escape closed the Workshop too")
        return failures

    await header.click()
    await dialog.wait_for()
    if shot:
        await page.screenshot(path=str(OUT_DIR / shot))
    # The Workshop's shortcuts, pressed with focus inside the dialog.
    # Focus on a button, not a field: the Workshop already ignores keys
    # typed into inputs, and buttons are where its shortcuts used to fire.
    await dialog.get_by_role("button", name="Cancel").focus()
    for key in ("x", "c", "a"):
        await page.keyboard.press(key)
    await page.wait_for_timeout(600)
    await dialog.get_by_role("radio", name="Something's broken").check()
    await dialog.get_by_placeholder("What were you trying to do").fill(f"{label}: keys check")
    await dialog.get_by_role("button", name="Send report").focus()
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(1500)

    status = await _item_status(item_id)
    if status != expected_status:
        failures.append(f"{label}: question went {expected_status} -> {status}")
    if await _reports_for(item_id) < before + 1:
        failures.append(f"{label}: Enter on Send report didn't file the report")
    done = page.get_by_role("button", name="Done", exact=True)
    if not await done.is_visible():
        failures.append(f"{label}: Enter on Send report didn't send (no confirmation)")
        return failures
    await done.click()
    await page.wait_for_timeout(500)
    if not await page.get_by_label("Close workshop").is_visible():
        failures.append(f"{label}: the Workshop closed")
    return failures


async def _reload(page: Any) -> None:
    await page.reload(wait_until="networkidle", timeout=90000)
    await page.wait_for_timeout(2000)


async def _open_popup(page: Any) -> None:
    await page.get_by_role("button", name="Edit question").first.click()
    await page.get_by_label("Close workshop").wait_for()
    await page.wait_for_timeout(800)


async def _escape_cases(page: Any, item_id: uuid.UUID, expected_status: str, label: str) -> list[str]:
    """Escape in the report dialog closes only the dialog, wherever focus is."""
    failures: list[str] = []
    header = page.get_by_role("button", name="Report a problem with this question")
    dialog = page.get_by_role("dialog", name="Report a problem")
    close = page.get_by_label("Close workshop")

    async def escape_with(focus: str) -> bool:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(800)
        if await dialog.is_visible():
            failures.append(f"{label}: Escape with focus on {focus} didn't close the report dialog")
        if not await close.is_visible():
            failures.append(f"{label}: Escape with focus on {focus} closed the Workshop too")
            return False
        return True

    for name in ("Cancel", "Send report"):
        await header.click()
        await dialog.wait_for()
        await page.wait_for_timeout(300)
        await dialog.get_by_role("button", name=name).focus()
        if not await escape_with(name):
            return failures
    # The "it's on its way" screen after sending, with focus on the page body.
    await header.click()
    await dialog.wait_for()
    await dialog.get_by_role("radio", name="Something's broken").check()
    await dialog.get_by_placeholder("What were you trying to do").fill(f"{label}: escape check")
    await dialog.get_by_role("button", name="Send report").click()
    await page.get_by_role("button", name="Done", exact=True).wait_for()
    await page.evaluate("() => document.activeElement?.blur?.()")
    if not await escape_with("the page body, on the sent screen"):
        return failures
    if (status := await _item_status(item_id)) != expected_status:
        failures.append(f"{label}: the Escape checks moved the question {expected_status} -> {status}")
    return failures


async def _sidebar_report(page: Any, item_id: uuid.UUID) -> list[str]:
    """Page mode: a report opened from the sidebar, cancelled, hands focus
    back to the sidebar button; the next Enter is that button's, not approve."""
    failures: list[str] = []
    side = page.get_by_role("button", name="Report a problem", exact=True)
    dialog = page.get_by_role("dialog", name="Report a problem")
    await side.click()
    await dialog.wait_for()
    await dialog.get_by_role("button", name="Cancel").click()
    await page.wait_for_timeout(800)
    on_side = await page.evaluate("() => document.activeElement?.textContent ?? ''")
    if "Report a problem" not in on_side:
        failures.append(f"sidebar report: focus didn't return to the sidebar button (got {on_side!r})")
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(1200)
    if (status := await _item_status(item_id)) != "pending":
        failures.append(f"sidebar report: Enter on the sidebar button moved the question pending -> {status}")
        return failures
    if await dialog.is_visible():
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(600)
    if not await page.get_by_label("Close workshop").is_visible():
        failures.append("sidebar report: the Workshop closed")
    return failures


async def main() -> None:
    w = await seed()
    async with get_session_factory()() as s:
        item = (await s.execute(
            select(QuestionBankItem).where(QuestionBankItem.title.like("Vertical angles%"))
            .order_by(QuestionBankItem.created_at.desc()).limit(1)
        )).scalar_one()
        item_id = item.id
        # No proposal left pending: a pending one gates approve/reject, which
        # would hide the bug this checks for.
        item.chat_messages = [
            {**m, "discarded": True} if m.get("proposal") and not m.get("superseded") else m
            for m in item.chat_messages or []
        ]
        await s.commit()
    failures: list[str] = []
    async with HarnessBrowser(WEB_BASE) as hb:
        async with hb.authed_page(w["teacher"], w["teacher_refresh"]) as page:
            await page.set_viewport_size({"width": 1440, "height": 1000})
            # 1. Review page: the Workshop inline, the question pending.
            await page.goto(f"{WEB_BASE}{w['review_path']}", wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(2000)
            failures += await _drive(page, item_id, "pending", "review page", None)
            # A filed report turns the flag into a "Reported" pill until the
            # page reloads, so each case starts from a fresh load.
            await _reload(page)
            failures += await _escape_cases(page, item_id, "pending", "review page")
            await _reload(page)
            failures += await _sidebar_report(page, item_id)

            # 2. Homework page: the Workshop as a popup over the page. An
            # approved question, so the popup's x (reject) would show.
            async with get_session_factory()() as s:
                row = await s.get(QuestionBankItem, item_id)
                assert row is not None
                row.status = "approved"
                await s.commit()
            await page.goto(f"{WEB_BASE}{w['review_path'].removesuffix('/review')}",
                            wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(2000)
            await _open_popup(page)
            failures += await _drive(page, item_id, "approved", "homework popup",
                                     "workshop-report-dialog-over-popup.png")
            await _reload(page)
            await _open_popup(page)
            failures += await _escape_cases(page, item_id, "approved", "homework popup")
            # With no dialog open, the Workshop's own shortcuts still work:
            # c toggles the chat panel. (Reopen it if a bug above closed it.)
            if not await page.get_by_label("Close workshop").is_visible():
                await page.get_by_role("button", name="Edit question").first.click()
                await page.get_by_label("Close workshop").wait_for()
                await page.wait_for_timeout(800)
            # The footer toggle's label says the chat's state ("💬 Hide" open).
            hide = page.get_by_role("button", name="Hide")
            was = await hide.count() > 0
            await page.get_by_label("Close workshop").focus()
            await page.keyboard.press("c")
            await page.wait_for_timeout(600)
            if (await hide.count() > 0) == was:
                failures.append("no dialog open: c didn't toggle the chat (shortcuts broken)")

            # 3. Enter on the focused header ✕ closes; it must not approve.
            # On the review page with the question pending, where an
            # approve would show in its status.
            async with get_session_factory()() as s:
                row = await s.get(QuestionBankItem, item_id)
                assert row is not None
                row.status = "pending"
                await s.commit()
            await page.goto(f"{WEB_BASE}{w['review_path']}", wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(2000)
            await page.get_by_label("Close workshop").focus()
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(1200)
            if (status := await _item_status(item_id)) != "pending":
                failures.append(f"Enter on the header close button moved the question pending -> {status}")
            if await page.get_by_label("Close workshop").is_visible():
                failures.append("Enter on the header close button didn't close the Workshop")
    if failures:
        raise SystemExit("FAIL\n  " + "\n  ".join(failures))
    print("PASS: shortcuts inert under the report dialog on both paths; reports filed; "
          "Escape closes only the dialog (any focus); Enter on the flag, ✕ and the "
          "sidebar button presses them; "
          "shortcuts work with no dialog")


if __name__ == "__main__":
    asyncio.run(main())
