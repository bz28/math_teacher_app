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
from urllib.parse import unquote

from playwright.async_api import Locator, Page, Route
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

_OUTCOME = "**/contact/lead/outcome"
_OK = {"status": "ok", "message": "ok"}


async def _record_outcomes(page: Page) -> list[dict]:
    """Mock the outcome endpoint and keep what the page reported."""
    seen: list[dict] = []

    async def outcome(route: Route) -> None:
        seen.append(json.loads(route.request.post_data or "{}"))
        await route.fulfill(status=200, json={"status": "ok"})

    await page.route(_OUTCOME, outcome)
    return seen


async def _settle(page: Page, ms: int = 500) -> None:
    """The outcome report is fire-and-forget; give it a beat to go out."""
    await page.wait_for_timeout(ms)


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
    calendar = False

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
        outcomes = await _record_outcomes(page)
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
        if await page.get_by_role("status").filter(has_text="Got it").count() \
                or await page.get_by_role("heading", name="Pick a time").count():
            issues.append("a failed send still moved on as if it went")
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
                calendar = True
                issues += await _book_a_slot(page)
                await _settle(page)
                if outcomes != [{
                    "contact_name": _LEAD["name"], "contact_email": _LEAD["email"],
                    "school_name": _LEAD["school"], "outcome": "booked",
                    "start_time": "2026-12-01T20:45:00.000Z",
                }]:
                    issues.append(f"a booking didn't tell the team it was booked, and when: {outcomes}")

    if len(bodies) != 3:
        issues.append(f"expected 3 lead POSTs (refused, failed, then retried), saw {len(bodies)}")
    elif bodies[-1] != {
        "contact_name": _LEAD["name"], "contact_email": _LEAD["email"],
        "school_name": _LEAD["school"], "role": "department_head", "topic": _LEAD["topic"],
        "next_step": "calendar" if calendar else "email", "edited": False,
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
    else:
        card = page.get_by_test_id("demo-card").filter(has_text="Demo booked")
        text = await card.inner_text()
        if _LEAD["email"] not in text or "invite" not in text:
            issues.append(f"the booked card doesn't say the invite goes to their email: {text!r}")
        await page.reload(wait_until="networkidle")
        if not await card.count():
            issues.append("a reload after booking lost the booked card")
        else:
            await card.get_by_role("button", name="Start over").click()
            if await page.input_value("#your-name") != "":
                issues.append("Start over after a booking didn't give an empty form")
    return issues


async def demo_embed_blocked_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """Cal.com's script never loads (blocked, offline): once step 1 has sent
    the lead, the card says the calendar didn't load, names the inbox we'll
    email times to, and tells the team. Without NEXT_PUBLIC_CALCOM_LINK the
    email promise is what shows anyway, so this passes on either build."""
    name, title = "demo_embed_blocked", "Demo booking when Cal.com is blocked"
    issues: list[str] = []
    async with browser.plain_page() as page:
        await page.route("**/contact/lead", lambda route: route.fulfill(status=200, json=_OK))
        outcomes = await _record_outcomes(page)
        await page.route(_EMBED_JS, lambda route: route.abort())
        await page.goto(f"{web_base.rstrip('/')}/demo", wait_until="networkidle", timeout=_TIMEOUT_MS)
        await page.wait_for_selector("#your-name", timeout=_TIMEOUT_MS)
        await _fill(page)
        await page.click('button[type="submit"]')
        pick = page.get_by_role("heading", name="Pick a time")
        failed = page.get_by_test_id("demo-card").filter(has_text="The calendar didn’t load")
        sent = page.get_by_role("status").filter(has_text="Got it, Dana")
        try:
            await pick.or_(sent).first.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return FlowResult(name, title, False, ["a sent lead showed neither the calendar nor the sent card"])
        calendar = bool(await pick.count())
        card = failed if calendar else sent
        if calendar:
            # They've moved on down the page; the swap must not pull focus back.
            await page.get_by_role("link", name="Read the Trust page").focus()
        try:
            # The fallback waits 8 s for the embed; allow for it.
            await card.wait_for(timeout=_TIMEOUT_MS + 10_000)
        except PlaywrightTimeoutError:
            return FlowResult(name, title, False, ["a blocked Cal.com embed never said the calendar didn't load"])
        text = await card.inner_text()
        if _LEAD["email"] not in text:
            issues.append("the fallback card doesn't name their email")
        if calendar:
            mail = await card.get_by_role("link", name="Email us your times").get_attribute("href") or ""
            issues += _times_mail_issues(mail, "calendar didn't load")
            if "support@veradicai.com" not in text or not await card.get_by_role("button", name="Copy address").count():
                issues.append("the calendar-failed card has no address to copy")
            news = await page.locator("p.sr-only[role=status]").inner_text()
            if "calendar didn’t load" not in news or _LEAD["email"] not in news:
                issues.append(f"the calendar failing wasn't announced to a screen reader: {news!r}")
            if await page.evaluate("() => document.activeElement && document.activeElement.textContent") \
                    != "Read the Trust page →":
                issues.append("the calendar-failed swap took focus from where they'd moved on to")
            await _settle(page)
            if [o.get("outcome") for o in outcomes] != ["calendar_failed"]:
                issues.append(f"the team wasn't told the calendar failed to load: {outcomes}")
    return FlowResult(name, title, not issues, issues)


async def demo_other_times_flow(
    browser: HarnessBrowser, web_base: str, api_base: str, seed: Seed,
) -> FlowResult:
    """The calendar's other ends: a double submit sends one lead; a reload
    keeps the calendar without a second lead; "Email me some times instead"
    names their inbox, offers the direct email for a later date, and tells
    the team; back to the calendar; editing with nothing changed sends
    nothing, and a changed email sends one lead marked edited."""
    name, title = "demo_other_times", "Demo visitor wants other times"
    issues: list[str] = []
    leads: list[dict] = []

    async def lead(route: Route) -> None:
        leads.append(json.loads(route.request.post_data or "{}"))
        await page.wait_for_timeout(300)  # a slow send, so a double click lands mid-flight
        await route.fulfill(status=200, json=_OK)

    async with browser.plain_page() as page:
        await page.route("**/contact/lead", lead)
        outcomes = await _record_outcomes(page)
        await page.route(_EMBED_JS, lambda route: route.fulfill(
            status=200, content_type="application/javascript", body=_FAKE_EMBED_JS,
        ))
        await page.goto(f"{web_base.rstrip('/')}/demo", wait_until="networkidle", timeout=_TIMEOUT_MS)
        await page.wait_for_selector("#your-name", timeout=_TIMEOUT_MS)
        await _fill(page)
        await page.dblclick('button[type="submit"]')
        pick = page.get_by_role("heading", name="Pick a time")
        sent = page.get_by_role("status").filter(has_text="Got it, Dana")
        try:
            await pick.or_(sent).first.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return FlowResult(name, title, False, ["a sent lead showed neither the calendar nor the sent card"])
        await _settle(page)
        if len(leads) != 1:
            issues.append(f"a double submit sent {len(leads)} leads")
        if not await pick.count():  # a build without the calendar: nothing more to choose
            return FlowResult(name, title, not issues, issues)

        await page.reload(wait_until="networkidle")
        try:
            await pick.wait_for(timeout=_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            issues.append("a reload lost their place and asked for their details again")
            return FlowResult(name, title, False, issues)
        try:
            issues += await _other_times(page, leads, outcomes)
        except PlaywrightTimeoutError as e:
            issues.append(f"a step of choosing other times never showed: {str(e).splitlines()[0]}")
    return FlowResult(name, title, not issues, issues)


def _times_mail_issues(href: str, where: str) -> list[str]:
    """The email to us is written for them: our address, the subject, who
    they are, and a blank line for their times."""
    body = unquote(href)
    want = (
        "mailto:support@veradicai.com",
        f"subject=Scheduling a Veradic demo, {_LEAD['school']}&",
        "Hi Veradic team,\n\nI'd like to set up a demo. These days and times work for me:\n\n- \n\n"
        f"{_LEAD['name']}, {_LEAD['school']}",
    )
    missing = [w for w in want if w not in body]
    if "times that work for me" in body.lower():
        missing.append("(no 'Times that work for me' label)")
    return [f"{where}: the email to us is missing {missing}: {href!r}"] if missing else []


async def _copy_issues(page: Page, card: Locator) -> list[str]:
    """The fallback for a browser with no mail app: copy our address."""
    await page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await card.get_by_role("button", name="Copy address").click()
    try:
        await card.get_by_text("The address is on your clipboard.").wait_for(timeout=_TIMEOUT_MS)
    except PlaywrightTimeoutError:
        return ["Copy address didn't say it copied"]
    got = await page.evaluate("() => navigator.clipboard.readText()")
    return [] if got == "support@veradicai.com" else [f"Copy address copied {got!r}"]


async def _other_times(page: Page, leads: list[dict], outcomes: list[dict]) -> list[str]:
    issues: list[str] = []
    pick = page.get_by_role("heading", name="Pick a time")
    ask = page.get_by_role("link", name="Email us times that work")
    issues += _times_mail_issues(await ask.get_attribute("href") or "", "under the calendar")
    await ask.click()
    card = page.get_by_test_id("demo-card").filter(has_text="Send us times that work, Dana")
    try:
        await card.wait_for(timeout=_TIMEOUT_MS)
    except PlaywrightTimeoutError:
        return issues + ["asking for other times showed no card of its own"]
    text = await card.inner_text()
    if _LEAD["email"] not in text or "support@veradicai.com" not in text:
        issues.append(f"the other-times card doesn't name our address and their inbox: {text!r}")
    if "we’ll email" in text.lower():
        issues.append("the other-times card still promises we'll email them times")
    again = await card.get_by_role("link", name="Open the email again").get_attribute("href") or ""
    issues += _times_mail_issues(again, "Open the email again")
    issues += await _copy_issues(page, card)
    await _settle(page)
    if [o.get("outcome") for o in outcomes] != ["wants_other_times"]:
        issues.append(f"the team wasn't told they want other times: {outcomes}")

    # Back from editing, no mail app just opened: the card mustn't say one did.
    await card.get_by_role("button", name="Wrong email? Edit your details").click()
    await page.click('button[type="submit"]')  # nothing changed
    await card.wait_for(timeout=_TIMEOUT_MS)
    if "should have opened" in await card.inner_text() or not await card.get_by_role(
            "link", name="Email us your times").count():
        issues.append("after editing, the other-times card still says their email app just opened")

    await card.get_by_role("button", name="Back to the calendar").click()
    await page.get_by_role("button", name="Edit details").click()
    await page.click('button[type="submit"]')  # nothing changed
    await pick.wait_for(timeout=_TIMEOUT_MS)
    await _settle(page)
    if len(leads) != 1:
        issues.append("editing details without changing them sent the lead again")

    await page.get_by_role("button", name="Edit details").click()
    await page.fill("#work-email", "dana.okafor@example.org")
    await page.click('button[type="submit"]')
    await pick.wait_for(timeout=_TIMEOUT_MS)
    await _settle(page)
    if len(leads) != 2 or leads[-1].get("contact_email") != "dana.okafor@example.org" \
            or leads[-1].get("edited") is not True:
        issues.append(f"a changed email didn't send one lead marked edited: {leads[1:]}")
    cfg = await page.evaluate("() => window.__calInline && window.__calInline.config")
    if not cfg or cfg.get("email") != "dana.okafor@example.org":
        issues.append(f"the calendar kept the old email after an edit: {cfg!r}")

    # A reload while editing keeps what they typed, so nothing goes out twice.
    await page.get_by_role("button", name="Edit details").click()
    await page.reload(wait_until="networkidle")
    if await page.input_value("#work-email") != "dana.okafor@example.org":
        issues.append("a reload while editing emptied the form")
    await page.click('button[type="submit"]')
    await pick.wait_for(timeout=_TIMEOUT_MS)
    await _settle(page)
    if len(leads) != 2:
        issues.append(f"resending unchanged details after a reload emailed the team again: {len(leads)} leads")
    return issues
