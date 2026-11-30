"""Browser flow on the public Book a demo page (/demo) — split from
flows.py to keep that file under the size limit. Same contract as every
flow there: a definitive Playwright signal fails a step, infra errors
raise and get dropped by `run_flows`.

The lead endpoint is mocked with page.route, so no email is sent and the
failure path is reachable on demand: the page must never thank a visitor
for a request the API refused."""

from __future__ import annotations

import json

from playwright.async_api import Page, Route
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from tests.harness.browser import HarnessBrowser
from tests.harness.flow_result import FLOW_TIMEOUT_MS as _TIMEOUT_MS
from tests.harness.flow_result import FlowResult
from tests.harness.seed import Seed

_LEAD = {
    "name": "Dana Okafor",
    "email": "dokafor@example.org",
    "school": "Westbrook Regional High School",
    "topic": "Algebra 2, ch. 5",
}


async def _fill(page: Page) -> None:
    await page.fill("#your-name", _LEAD["name"])
    await page.fill("#work-email", _LEAD["email"])
    await page.fill("#school-or-district", _LEAD["school"])
    await page.get_by_text("Department head", exact=True).click()
    await page.fill("#topic", _LEAD["topic"])


async def demo_request_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """A visitor fills the demo form. When the API refuses the details (422)
    they're told to fix them, not to retry; when the send fails (500) they
    see an error with an email fallback, keep what they typed, and see no
    thanks; a retry that goes through shows the sent card, and the API got
    the fields the form asked for (role from the "I'm a…" choice, the topic)."""
    name, title = "demo_request", "Visitor books a demo"
    issues: list[str] = []
    bodies: list[dict] = []
    statuses = [422, 500, 200]  # one per submit, in order

    async def lead(route: Route) -> None:
        if route.request.method != "POST":
            await route.continue_()
            return
        bodies.append(json.loads(route.request.post_data or "{}"))
        status = statuses.pop(0)
        body = {"status": "ok", "message": "ok"} if status == 200 else {"detail": "refused"}
        await route.fulfill(status=status, json=body)

    async with browser.plain_page() as page:
        await page.route("**/contact/lead", lead)
        # networkidle, not domcontentloaded: the form must be hydrated before
        # it is filled, or the browser posts it natively and reloads the page.
        # /demo is a static page with no polling, so it does go idle.
        await page.goto(f"{web_base.rstrip('/')}/demo", wait_until="networkidle", timeout=_TIMEOUT_MS)
        try:
            await page.wait_for_selector("#your-name", timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return FlowResult(name, title, False, ["the demo form never rendered (#your-name)"])
        await _fill(page)
        await page.click('button[type="submit"]')
        try:
            refused = page.get_by_role("alert").filter(has_text="couldn’t accept those details")
            await refused.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a refused (422) send did not say the details need fixing")
        if await page.get_by_role("button", name="Try again").count():
            issues.append("a refused (422) send offered 'Try again', which can't succeed")

        await page.click('button[type="submit"]')

        # Filtered: Next.js renders its own (empty) role="alert" route announcer.
        alert = page.get_by_role("alert").filter(has_text="didn’t send")
        try:
            await alert.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a failed send showed no error")
        else:
            href = await alert.get_by_role("link").get_attribute("href") or ""
            if "mailto:" not in href or "dokafor%40example.org" not in href:
                issues.append(f"the error's email fallback does not carry their details: {href!r}")
        if await page.get_by_role("status").count():
            issues.append("a failed send still showed the sent card")
        if await page.input_value("#your-name") != _LEAD["name"]:
            issues.append("a failed send lost what they typed")

        await page.click('button[type="submit"]')
        try:
            await page.get_by_role("status").filter(has_text="Got it, Dana").wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a send that went through never showed the sent card")

    if len(bodies) != 3:
        issues.append(f"expected 3 lead POSTs (refused, failed, then retried), saw {len(bodies)}")
    elif bodies[-1] != {
        "contact_name": _LEAD["name"], "contact_email": _LEAD["email"],
        "school_name": _LEAD["school"], "role": "department_head", "topic": _LEAD["topic"],
    }:
        issues.append(f"the lead sent the wrong fields: {bodies[-1]}")
    return FlowResult(name, title, not issues, issues)
