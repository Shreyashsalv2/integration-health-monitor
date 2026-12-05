"""Connectors: one class per third-party integration.

Each connector knows its endpoint and how to validate the response. A probe
fails if the call errors, returns a non-2xx status, or the payload is invalid.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx


class InvalidPayload(Exception):
    """The integration answered, but not with the data we rely on."""


class Connector(ABC):
    name: str
    label: str
    url: str
    timeout: float = 5.0

    async def probe(self, client: httpx.AsyncClient) -> str:
        """Call the integration once. Returns a short detail string or raises."""
        response = await client.get(self.url, timeout=self.timeout)
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as exc:
            raise InvalidPayload("response is not JSON") from exc
        try:
            return self.validate(data)
        except (KeyError, TypeError, IndexError) as exc:
            raise InvalidPayload(f"missing field: {exc}") from exc

    @abstractmethod
    def validate(self, data: Any) -> str:
        """Check the payload and return a one-line summary of it."""


class GitHubStatus(Connector):
    name = "github_status"
    label = "GitHub Status"
    url = "https://www.githubstatus.com/api/v2/status.json"

    def validate(self, data: Any) -> str:
        status = data["status"]
        return f"{status['indicator']}: {status['description']}"


class OpenMeteo(Connector):
    name = "open_meteo"
    label = "Open-Meteo weather"
    url = "https://api.open-meteo.com/v1/forecast?latitude=28.61&longitude=77.21&current=temperature_2m"

    def validate(self, data: Any) -> str:
        temp = data["current"]["temperature_2m"]
        if not isinstance(temp, (int, float)):
            raise InvalidPayload("temperature is not a number")
        return f"New Delhi {temp} °C"


class Frankfurter(Connector):
    name = "frankfurter"
    label = "Frankfurter FX rates"
    url = "https://api.frankfurter.dev/v1/latest?from=USD&to=INR"

    def validate(self, data: Any) -> str:
        rate = data["rates"]["INR"]
        if not isinstance(rate, (int, float)) or rate <= 0:
            raise InvalidPayload("rate is not a positive number")
        return f"1 USD = {rate} INR ({data['date']})"


class WikipediaSummary(Connector):
    name = "wikipedia"
    label = "Wikipedia REST"
    url = "https://en.wikipedia.org/api/rest_v1/page/summary/API"

    def validate(self, data: Any) -> str:
        title = data["title"]
        if not title:
            raise InvalidPayload("empty title")
        return f"page: {title}"


def default_connectors() -> list[Connector]:
    return [GitHubStatus(), OpenMeteo(), Frankfurter(), WikipediaSummary()]
