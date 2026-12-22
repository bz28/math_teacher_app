"""schools.kind stays out of every school SELECT, INSERT and RETURNING, so
the next release can drop it while this one still serves (sk1000112).
Delete this file with the column."""

from sqlalchemy import inspect, select

from api.models.school import School


def test_the_mapper_never_names_kind() -> None:
    assert "kind" not in str(select(School).compile())
    assert "kind" not in inspect(School).columns
    # The table still has it, so the migrations and models agree.
    assert "kind" in School.__table__.c
