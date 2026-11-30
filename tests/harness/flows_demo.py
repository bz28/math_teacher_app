"""Browser flow on the public Book a demo page (/demo) — split from
flows.py to keep that file under the size limit. Same contract as every
flow there: a definitive Playwright signal fails a step, infra errors
raise and get dropped by `run_flows`.

The lead endpoint is mocked with page.route, so no email is sent and the
failure path is reachable on demand: the page must never thank a visitor
for a request the API refused.

When the web build has NEXT_PUBLIC_CALCOM_LINK (the harness workflow sets
it), step 2 is Cal.com's embed. Its script (embed.js) is replaced by
_FAKE_EMBED_JS, which renders one slot button and fires Cal.com's events,
so nothing reaches Cal.com and nothing is booked."""

from __future__ import annotations

import json

from playwright.async_api import Page, Route
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from tests.harness.browser import HarnessBrowser
from tests.harness.flow_result import FLOW_TIMEOUT_MS as _TIMEOUT_MS
from tests.harness.flow_result import FlowResult
from tests.harness.seed import Seed

# Stands in for https://app.cal.com/embed/embed.js. The page's loader stub
# (from @calcom/embed-react) queues every Cal(...) call on Cal.q; this
# drains that queue and takes later calls: "inline" draws one slot button,
# "on" registers listeners, and the button fires bookingSuccessfulV2 the way
# Cal.com does. window.__calInline keeps what the page prefilled.
_FAKE_EMBED_JS = """
(function () {
  var listeners = {};
  function fire(action, data) {
    (listeners[action] || []).forEach(function (cb) {
      cb({ detail: { type: action, namespace: "", fullType: action, data: data } });
    });
  }
  function handle(args) {
    var cmd = args[0], arg = args[1];
    if (cmd === "on") (listeners[arg.action] = listeners[arg.action] || []).push(arg.callback);
    if (cmd === "inline") {
      var el = typeof arg.elementOrSelector === "string"
        ? document.querySelector(arg.elementOrSelector) : arg.elementOrSelector;
      window.__calInline = { calLink: arg.calLink, config: arg.config };
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = "Fake slot";
      b.onclick = function () {
        fire("bookingSuccessfulV2", { uid: "fake", title: "Veradic demo", status: "ACCEPTED",
          startTime: "2026-12-01T20:45:00Z", endTime: "2026-12-01T21:15:00Z",
          eventTypeId: 1, paymentRequired: false, isRecurring: false });
      };
      el.appendChild(b);
      setTimeout(function () { fire("linkReady", {}); }, 300);
    }
  }
  var queued = window.Cal.q || [];
  window.Cal.q = { push: handle };
  for (var i = 0; i < queued.length; i++) handle(queued[i]);
})();
"""
_EMBED_JS = "**/embed/embed.js"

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
        await page.route(_EMBED_JS, lambda route: route.fulfill(
            status=200, content_type="application/javascript", body=_FAKE_EMBED_JS,
        ))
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
        sent = page.get_by_role("status").filter(has_text="Got it, Dana")
        pick = page.get_by_role("heading", name="Pick a time")
        try:
            await sent.or_(pick).first.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a send that went through showed neither the sent card nor the calendar")
        else:
            if await pick.count():
                issues += await _book_a_slot(page)


    if len(bodies) != 3:
        issues.append(f"expected 3 lead POSTs (refused, failed, then retried), saw {len(bodies)}")
    elif bodies[-1] != {
        "contact_name": _LEAD["name"], "contact_email": _LEAD["email"],
        "school_name": _LEAD["school"], "role": "department_head", "topic": _LEAD["topic"],
    }:
        issues.append(f"the lead sent the wrong fields: {bodies[-1]}")
    return FlowResult(name, title, not issues, issues)


async def _book_a_slot(page: Page) -> list[str]:
    """Step 2 with the fake embed: the calendar is prefilled from step 1,
    and Cal.com's booking event swaps in our own confirmation."""
    issues: list[str] = []
    slot = page.get_by_role("button", name="Fake slot")
    try:
        await slot.wait_for(timeout=_TIMEOUT_MS)
    except PlaywrightTimeoutError:
        return ["step 2 never drew Cal.com's embed"]
    # Outlast the page's 8 s fallback: a calendar that loaded (linkReady
    # heard) must stay, not swap to the email promise under the visitor.
    await page.wait_for_timeout(9000)
    if not await slot.is_visible():
        return ["a calendar that loaded still fell back to email after 8 s (linkReady not heard)"]
    await slot.click()
    cfg = await page.evaluate("() => window.__calInline && window.__calInline.config")
    if not cfg or cfg.get("name") != _LEAD["name"] or cfg.get("email") != _LEAD["email"] \
            or _LEAD["topic"] not in cfg.get("notes", ""):
        issues.append(f"the calendar was not prefilled from step 1: {cfg!r}")
    try:
        await page.get_by_role("heading", name="Demo booked").wait_for(timeout=_TIMEOUT_MS)
    except PlaywrightTimeoutError:
        issues.append("Cal.com's booking event never showed our confirmation")
    return issues


async def demo_embed_blocked_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """Cal.com's script never loads (blocked, offline): once step 1 has sent
    the lead, the card falls back to the email promise instead of an empty
    calendar. Without NEXT_PUBLIC_CALCOM_LINK that promise is what shows
    anyway, so this passes on either build."""
    name, title = "demo_embed_blocked", "Demo booking when Cal.com is blocked"
    async with browser.plain_page() as page:
        await page.route("**/contact/lead", lambda route: route.fulfill(
            status=200, json={"status": "ok", "message": "ok"},
        ))
        await page.route(_EMBED_JS, lambda route: route.abort())
        await page.goto(f"{web_base.rstrip('/')}/demo", wait_until="networkidle", timeout=_TIMEOUT_MS)
        await page.wait_for_selector("#your-name", timeout=_TIMEOUT_MS)
        await _fill(page)
        await page.click('button[type="submit"]')
        try:
            # The fallback waits 8 s for the embed; allow for it.
            await page.get_by_role("status").filter(has_text="Got it, Dana").wait_for(timeout=_TIMEOUT_MS + 10_000)
        except PlaywrightTimeoutError:
            return FlowResult(name, title, False, ["a blocked Cal.com embed never fell back to the email promise"])
    return FlowResult(name, title, True, [])
