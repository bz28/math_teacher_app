"""The interactive API docs and the OpenAPI spec are served only outside
production (api/main.py serves_api_docs)."""

from httpx import AsyncClient

from api.main import serves_api_docs


def test_docs_are_off_in_production() -> None:
    assert not serves_api_docs("production")
    assert not serves_api_docs("staging")
    assert serves_api_docs("development")


async def test_docs_follow_the_setting(client: AsyncClient) -> None:
    # The suite runs with APP_ENV=test, where the docs stay on.
    assert (await client.get("/openapi.json")).status_code == 200
