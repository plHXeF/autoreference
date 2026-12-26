import os

import pytest

from autoreference.config import Settings
from autoreference.providers.crossref import CrossrefProvider
from autoreference.providers.openalex import OpenAlexProvider

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("AUTOREFERENCE_LIVE_TEST") != "1",
        reason="set AUTOREFERENCE_LIVE_TEST=1 to call public scholarly APIs",
    ),
]

QUERY = "Deep learning LeCun Bengio Hinton Nature 2015"
EXPECTED_DOI = "10.1038/nature14539"


async def _stop_on_limit(response):
    if response.status_code == 429:
        pytest.fail("HTTP 429 from scholarly API. Stopping without retry.")


async def test_crossref_public_no_key_smoke() -> None:
    settings = Settings(request_timeout_seconds=10)
    provider = CrossrefProvider(headers=settings.public_api_headers(), timeout=10)
    provider.client.event_hooks["response"].append(_stop_on_limit)
    try:
        results = await provider.search(QUERY, 3)
    finally:
        await provider.close()
    assert any(candidate.doi == EXPECTED_DOI for candidate in results)


async def test_openalex_public_no_key_smoke() -> None:
    settings = Settings(request_timeout_seconds=10)
    provider = OpenAlexProvider(headers=settings.public_api_headers(), timeout=10)
    provider.client.event_hooks["response"].append(_stop_on_limit)
    try:
        results = await provider.search(QUERY, 3)
    finally:
        await provider.close()
    assert any(candidate.doi == EXPECTED_DOI for candidate in results)
