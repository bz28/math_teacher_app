"""readings' final answers in the schema's shape

Revision ID: fx1000108
Revises: dt1000107
Create Date: 2026-12-12 00:00:00.000000

The reader sometimes wrote a final answer with the step fields (`latex`,
`plain_english`) instead of `answer_latex` / `answer_plain`, or left one
of the pair out. Five submissions were stored that way, and the
student's submission endpoint answered 500 for each, so their homework
page came up blank. The reader's output is normalized from now on
(api/core/extraction_shape.py); this puts the stored readings — on
submissions and on the attempts a retake replaced — into the same
shape, by the same rule, inlined so the migration never changes with
the app code:

  answer_latex  ← answer_latex if a string, else latex, else ""
  answer_plain  ← answer_plain if a string, else plain_english, else ""

Only rows with a final answer missing either field are touched; every
other reading is left byte-for-byte as it was. Downgrade is a no-op —
the old shape was the bug.
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "fx1000108"
down_revision = "dt1000107"
branch_labels = None
depends_on = None

_RENAMES = (("answer_latex", "latex"), ("answer_plain", "plain_english"))


def _fixed(fa: object) -> object:
    if not isinstance(fa, dict):
        return fa
    out = dict(fa)
    for field, stray in _RENAMES:
        stray_value = out.pop(stray, None)
        if not isinstance(out.get(field), str):
            out[field] = stray_value if isinstance(stray_value, str) else ""
    return out


def upgrade() -> None:
    bind = op.get_bind()
    for table in ("submissions", "submission_attempts"):
        rows = bind.execute(sa.text(f"""
            SELECT id, extraction::text FROM {table} AS t
            WHERE json_typeof(t.extraction -> 'final_answers') = 'array'
              AND EXISTS (
                SELECT 1 FROM json_array_elements(t.extraction -> 'final_answers') AS fa
                WHERE json_typeof(fa) = 'object'
                  AND (json_typeof(fa -> 'answer_latex') IS DISTINCT FROM 'string'
                       OR json_typeof(fa -> 'answer_plain') IS DISTINCT FROM 'string')
              )
        """)).all()
        for row_id, raw in rows:
            extraction = json.loads(raw)
            extraction["final_answers"] = [_fixed(fa) for fa in extraction["final_answers"]]
            bind.execute(
                sa.text(f"UPDATE {table} SET extraction = CAST(:e AS json) WHERE id = :id"),
                {"e": json.dumps(extraction), "id": row_id},
            )


def downgrade() -> None:
    pass
