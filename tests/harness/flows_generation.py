"""Generation journeys on the homework page for the flow harness (see
flows.py for the contract). No LLM: the generate call and the job it
returns are answered by the browser itself (page.route), so nothing is
queued server-side and nothing is billed."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
from playwright.async_api import Route
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from tests.harness.browser import HarnessBrowser
from tests.harness.flow_result import FLOW_TIMEOUT_MS as _TIMEOUT_MS
from tests.harness.flow_result import FlowResult
from tests.harness.seed import Seed

_WEB_CONSTANTS = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "constants.ts"


def _poll_ceiling_ms() -> int:
    """The homework page's per-job poll ceiling (BANK_JOB_POLL_LIMIT_MS),
    read from the web app's constants so a flow that fast-forwards past it
    follows the app rather than a copy of the number."""
    src = _WEB_CONSTANTS.read_text()
    m = re.search(r"export const BANK_JOB_POLL_LIMIT_MS = ([\d\s*_]+);", src)
    if m is None:
        raise RuntimeError(f"BANK_JOB_POLL_LIMIT_MS not found as a numeric product in {_WEB_CONSTANTS}")
    ms = 1
    for factor in m.group(1).split("*"):
        ms *= int(factor.strip().replace("_", ""))
    return ms


def _fake_job(seed: Seed, job_id: str) -> dict[str, object]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": job_id, "course_id": seed.course_id, "unit_id": seed.unit_id,
        "mode": "generate", "status": "running", "requested_count": 5,
        "difficulty": "medium", "constraint": None, "produced_count": 0,
        "error_message": None, "notice": None, "parent_question_id": None,
        "created_at": now, "updated_at": now,
    }


async def generation_survives_leaving_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """A draft homework with no problems -> Generate problems (5) -> the
    banner says what's coming -> leave for the course page -> come back:
    the banner is still there, not the empty 'Let's add some problems'
    hero that invites a second, paid generation."""
    name, title = "generation_survives_leaving", "Teacher leaves while problems generate"
    issues: list[str] = []
    async with httpx.AsyncClient(base_url=api_base, timeout=30) as client:
        r = await client.post(
            f"/teacher/courses/{seed.course_id}/assignments",
            json={"title": "Generation flow HW", "type": "homework", "unit_ids": [seed.unit_id]},
            headers={"Authorization": f"Bearer {seed.teacher_token}"},
        )
        r.raise_for_status()
        hw_id = r.json()["id"]
    job_id = str(uuid.uuid4())
    job = _fake_job(seed, job_id)

    async def answer(route: Route) -> None:
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(job))

    hw_url = f"{web_base.rstrip('/')}/school/teacher/courses/{seed.course_id}/homework/{hw_id}"
    banner = re.compile(r"Generating 5 problems · usually 1–2 minutes")
    async with browser.authed_page(seed.teacher_token, seed.teacher_refresh) as page:
        await page.route(re.compile(r"/question-bank/generate$"), answer)
        await page.route(re.compile(rf"/question-bank/generation-jobs/{job_id}$"), answer)
        await page.goto(hw_url, wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        try:
            await page.get_by_role("button", name=re.compile(r"Generate problems")).click(timeout=_TIMEOUT_MS)
            dialog = page.locator("form", has_text="Generate more questions")
            await dialog.get_by_role("button", name="5", exact=True).click(timeout=_TIMEOUT_MS)
            await dialog.get_by_role("button", name="Figures").click(timeout=_TIMEOUT_MS)  # Save to
            await dialog.get_by_role("button", name="Generate ▸").click(timeout=_TIMEOUT_MS)
            await page.get_by_text(banner).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("starting a generation did not show the generating banner")
            return FlowResult(name, title, False, issues)
        await page.goto(
            f"{web_base.rstrip('/')}/school/teacher/courses/{seed.course_id}?tab=homework",
            wait_until="domcontentloaded", timeout=_TIMEOUT_MS,
        )
        await page.goto(hw_url, wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        try:
            await page.get_by_text(banner).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("after leaving and coming back, the running generation was forgotten")
        if await page.get_by_text("Let's add some problems").count():
            issues.append("the empty hero offers to generate again while a generation runs")
        # The job fails while she watches: she sees the stalled banner once,
        # and the page forgets the job, so the next visit doesn't repeat it.
        job["status"] = "failed"
        stalled = page.get_by_text(re.compile(r"Generation stalled"))
        try:
            await stalled.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a failed generation did not show the stalled banner")
            return FlowResult(name, title, False, issues)
        remembered = await page.evaluate("k => sessionStorage.getItem(k)", f"hw-gen-{hw_id}")
        if remembered is not None:
            issues.append("the page still remembers a job that already failed")
        await page.goto(
            f"{web_base.rstrip('/')}/school/teacher/courses/{seed.course_id}?tab=homework",
            wait_until="domcontentloaded", timeout=_TIMEOUT_MS,
        )
        await page.goto(hw_url, wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        try:
            await page.get_by_text("Let's add some problems").wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("after the failure, the page did not settle on the empty homework")
        if await stalled.count():
            issues.append("the stalled banner came back on the next visit")
    return FlowResult(name, title, not issues, issues)


async def generation_key_keeps_every_job_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """The stored job list (hw-gen-<id>) is what the question review reads
    to hold Publish, so the homework page must never drop a job from it
    that may still be writing:

    - a wizard's job the page hasn't loaded yet, when Generate more lands
      first (the wizard's job lookup is held back here), and
    - a job the page stopped polling at its ceiling (BANK_JOB_POLL_LIMIT_MS),
      which the server still says is running (the page's clock is
      fast-forwarded past it), and
    - a job whose lookup failed with a 503 rather than a 404.
    """
    name, title = "generation_key_keeps_every_job", "The stored job list keeps every running job"
    issues: list[str] = []
    poll_ceiling_ms = _poll_ceiling_ms()  # before any setup, so a moved constant fails first
    async with httpx.AsyncClient(base_url=api_base, timeout=30) as client:
        r = await client.post(
            f"/teacher/courses/{seed.course_id}/assignments",
            json={"title": "Generation key flow HW", "type": "homework", "unit_ids": [seed.unit_id]},
            headers={"Authorization": f"Bearer {seed.teacher_token}"},
        )
        r.raise_for_status()
        hw_id = r.json()["id"]
    wizard_id, more_id = str(uuid.uuid4()), str(uuid.uuid4())
    wizard_job, more_job = _fake_job(seed, wizard_id), _fake_job(seed, more_id)
    release_wizard = asyncio.Event()

    wizard_lookups = 0

    async def answer_wizard(route: Route) -> None:
        nonlocal wizard_lookups
        wizard_lookups += 1
        if wizard_lookups == 1:  # a blip on the first visit
            await route.fulfill(status=503, content_type="application/json", body='{"detail": "unavailable"}')
            return
        await release_wizard.wait()
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(wizard_job))

    async def answer_more(route: Route) -> None:
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(more_job))

    key = f"hw-gen-{hw_id}"
    stored = "k => JSON.parse(sessionStorage.getItem(k) ?? 'null')"
    hw_url = f"{web_base.rstrip('/')}/school/teacher/courses/{seed.course_id}/homework/{hw_id}"
    async with browser.authed_page(seed.teacher_token, seed.teacher_refresh) as page:
        await page.clock.install()
        await page.route(re.compile(rf"/question-bank/generation-jobs/{wizard_id}$"), answer_wizard)
        await page.route(re.compile(r"/question-bank/generate$"), answer_more)
        await page.route(re.compile(rf"/question-bank/generation-jobs/{more_id}$"), answer_more)
        await page.goto(hw_url, wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        # As the new-homework wizard leaves it.
        await page.evaluate("([k, id]) => sessionStorage.setItem(k, JSON.stringify([id]))", [key, wizard_id])
        # The first lookup fails with a 503: not an answer, so the job stays stored.
        await page.reload(wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        try:
            await page.get_by_role("button", name=re.compile(r"Generate problems")).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("the homework page did not load")
            return FlowResult(name, title, False, issues)
        for _ in range(20):
            if wizard_lookups >= 1:
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.5)
        ids = await page.evaluate(stored, key)
        if ids != [wizard_id]:
            issues.append(f"a failed lookup (503) dropped the wizard's job from the stored list: {ids}")
            await page.evaluate("([k, id]) => sessionStorage.setItem(k, JSON.stringify([id]))", [key, wizard_id])
        await page.reload(wait_until="domcontentloaded", timeout=_TIMEOUT_MS)
        try:
            await page.get_by_role("button", name=re.compile(r"Generate problems")).click(timeout=_TIMEOUT_MS)
            dialog = page.locator("form", has_text="Generate more questions")
            await dialog.get_by_role("button", name="5", exact=True).click(timeout=_TIMEOUT_MS)
            await dialog.get_by_role("button", name="Figures").click(timeout=_TIMEOUT_MS)  # Save to
            await dialog.get_by_role("button", name="Generate ▸").click(timeout=_TIMEOUT_MS)
            await page.get_by_text(re.compile(r"Generating 5 problems")).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            release_wizard.set()
            issues.append("starting a generation did not show the generating banner")
            return FlowResult(name, title, False, issues)
        ids = await page.evaluate(stored, key)
        if ids != [wizard_id, more_id]:
            issues.append(f"Generate more before the wizard's job loaded left the stored list as {ids}")
        release_wizard.set()
        try:
            await page.get_by_text(re.compile(r"Generating 10 problems")).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("once the wizard's job loaded, the banner did not track both jobs")
        ids = await page.evaluate(stored, key)
        if ids != [wizard_id, more_id]:
            issues.append(f"once the wizard's job loaded, the stored list was {ids}")
        # Past the page's poll ceiling, with both jobs still running on the server.
        await page.clock.fast_forward(poll_ceiling_ms + 10_000)
        try:
            await page.get_by_text(re.compile(r"Generation stalled")).wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("past the poll ceiling the page did not show the stalled banner")
        ids = await page.evaluate(stored, key)
        if ids != [wizard_id, more_id]:
            issues.append(f"the page dropped jobs it stopped polling but the server still runs: {ids}")
    return FlowResult(name, title, not issues, issues)
