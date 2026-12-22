"""Teacher Pro's Stripe columns stay out of every user SELECT and INSERT,
so the next release can drop them while this one still serves (ts1000111).
Delete this file with the columns."""

from sqlalchemy import inspect, select

from api.models.user import User


def test_the_mapper_never_names_the_stripe_columns() -> None:
    assert "stripe" not in str(select(User).compile())
    assert not [c for c in inspect(User).columns.keys() if "stripe" in c]
    # The table still has them, so the migrations and models agree.
    assert "stripe_customer_id" in User.__table__.c
