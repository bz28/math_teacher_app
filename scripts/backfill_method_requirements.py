"""Add the AI tagger's method tags to questions the migration backfilled.

Migration wt1000110 tagged every existing question with the keyword net
alone. New and edited questions get the net's tags plus the AI's
(api/core/method_requirements.py); this gives existing ones the same,
with the same call the app makes on a teacher's edit.

SAFETY
  * Dry run by default: calls no model, writes nothing, lists the
    questions it would classify. `--apply` makes one Haiku call per
    question (~$0.0018 each; ~$0.60 for 321) and writes.
  * Only questions no teacher has tagged (`method_requirements_teacher_set`
    false). Each write re-reads the row under a lock and is skipped if a
    teacher tagged it, or its text or tags changed, meanwhile.
  * Only ever ADDS: each type the AI finds that the row doesn't already
    hold, and only an AI tag that meets the definitions (`ai_tag_holds`),
    exactly as a save stores it. Nothing stored is dropped or reworded. A failed or timed-out AI
    call is reported and its row left as it was.
  * Never regrades: grades are untouched; tags apply to grading that runs
    after (new submissions, regrades).
  * Prints short ids only. Safe to re-run.

USAGE
  export DATABASE_URL=<prod url, postgresql+asyncpg://...>
  python -m scripts.backfill_method_requirements            # dry run
  python -m scripts.backfill_method_requirements --apply    # PAID: classify and write
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select


def _show(tags: Sequence[Mapping[str, Any]] | None) -> str:
    return ", ".join(f"{t['type']}({t['phrase'][:30]})" for t in tags or []) or "-"


def added_tags(before: Any, found: Sequence[Mapping[str, Any]], normalize: Any) -> Any:
    """The stored tags plus each type the AI found that they lack."""
    have = {t.get("type") for t in before or [] if isinstance(t, Mapping)}
    return normalize([*(before or []), *(t for t in found if t.get("type") not in have)])


async def main(apply: bool) -> None:
    from api.core.method_requirements import _llm_method_requirements, ai_tag_holds, normalize_tags
    from api.database import get_session_factory
    from api.models.question_bank import QuestionBankItem

    async with get_session_factory()() as db:
        rows = (await db.execute(
            select(QuestionBankItem.id, QuestionBankItem.question, QuestionBankItem.method_requirements)
            .where(QuestionBankItem.method_requirements_teacher_set.is_(False))
            .order_by(QuestionBankItem.created_at)
        )).all()
        await db.rollback()  # no transaction left open through the AI calls
        print(f"{len(rows)} questions no teacher has tagged")
        if not apply:
            print(f"Dry run: nothing classified or written. --apply makes {len(rows)} Haiku calls.")
            return
        changed = failed = 0
        for item_id, question, before in rows:
            found = await _llm_method_requirements(question)
            if found is None:  # an error or the time box: never a "no tags"
                failed += 1
                print(f"  FAILED {str(item_id)[:8]}: the AI call failed or timed out; left as it was")
                continue
            # Only AI tags that meet the definitions, as every save applies
            # them (combine_method_requirements): never "Explain your
            # reasoning" or "Write a two-column proof" as a tag.
            found = [t for t in found if ai_tag_holds(t, question)]
            tags = added_tags(before, found, normalize_tags)
            if tags == (before or []):
                continue
            item = (await db.execute(
                select(QuestionBankItem).where(QuestionBankItem.id == item_id).with_for_update()
            )).scalar_one_or_none()
            if (item is None or item.method_requirements_teacher_set or item.question != question
                    or (item.method_requirements or []) != (before or [])):
                await db.rollback()
                print(f"  skip   {str(item_id)[:8]}: changed meanwhile")
                continue
            item.method_requirements = tags
            await db.commit()
            changed += 1
            print(f"  wrote  {str(item_id)[:8]}: {_show(before)} -> {_show(tags)}")
        print(f"Changed {changed} of {len(rows)}; {failed} failed (re-run to retry them).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="classify and write (default: dry run)")
    asyncio.run(main(parser.parse_args().apply))
