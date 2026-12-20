"""Email sends never write recipient addresses (or subjects, which can
carry a course or a person's name) to the logs: logs outlive the people
they would name and reach every log sink."""

from __future__ import annotations

import logging

import pytest

from api.core import email as mod

TO = ["ava.thompson@school.org"]


@pytest.mark.parametrize("outcome", ["no_key", "sent", "failed"])
async def test_email_logs_carry_no_address(
    outcome: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(mod.settings, "resend_api_key", "" if outcome == "no_key" else "re_fake")

    def send(_: dict) -> None:
        if outcome == "failed":
            raise RuntimeError("resend down")

    monkeypatch.setattr(mod.resend.Emails, "send", send)
    with caplog.at_level(logging.DEBUG, logger=mod.logger.name):
        await mod.deliver_email(to=TO, subject="Ava Thompson's invite to Algebra", html="<p>hi</p>")
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert logged  # something was logged
    assert "ava.thompson" not in logged and "Ava Thompson" not in logged
