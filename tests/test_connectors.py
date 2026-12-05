import httpx
import pytest

from app.connectors import (
    Frankfurter,
    GitHubStatus,
    InvalidPayload,
    OpenMeteo,
    WikipediaSummary,
    default_connectors,
)


def client_returning(status=200, json=None, text=None):
    def handler(request):
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=json)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "connector, payload, expected",
    [
        (
            GitHubStatus(),
            {"status": {"indicator": "none", "description": "All Systems Operational"}},
            "none: All Systems Operational",
        ),
        (OpenMeteo(), {"current": {"temperature_2m": 21.4}}, "New Delhi 21.4 °C"),
        (Frankfurter(), {"date": "2026-12-04", "rates": {"INR": 84.5}}, "1 USD = 84.5 INR (2026-12-04)"),
        (WikipediaSummary(), {"title": "API"}, "page: API"),
    ],
)
async def test_valid_payloads(connector, payload, expected):
    async with client_returning(json=payload) as client:
        assert await connector.probe(client) == expected


@pytest.mark.anyio
async def test_missing_field_is_invalid_payload():
    async with client_returning(json={"unexpected": True}) as client:
        with pytest.raises(InvalidPayload, match="missing field"):
            await GitHubStatus().probe(client)


@pytest.mark.anyio
async def test_non_json_is_invalid_payload():
    async with client_returning(text="<html>maintenance</html>") as client:
        with pytest.raises(InvalidPayload, match="not JSON"):
            await WikipediaSummary().probe(client)


@pytest.mark.anyio
async def test_wrong_type_is_invalid_payload():
    async with client_returning(json={"current": {"temperature_2m": "hot"}}) as client:
        with pytest.raises(InvalidPayload):
            await OpenMeteo().probe(client)


@pytest.mark.anyio
async def test_negative_rate_is_invalid_payload():
    async with client_returning(json={"date": "x", "rates": {"INR": -1}}) as client:
        with pytest.raises(InvalidPayload):
            await Frankfurter().probe(client)


@pytest.mark.anyio
async def test_http_error_status_raises():
    async with client_returning(status=503, json={}) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await GitHubStatus().probe(client)


def test_default_connectors_have_unique_names_and_https_urls():
    conns = default_connectors()
    assert len({c.name for c in conns}) == len(conns) == 4
    assert all(c.url.startswith("https://") for c in conns)
