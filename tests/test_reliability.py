import json
from pathlib import Path

import httpx

from autoreference.exporters import export_bibtex
from autoreference.matching import deduplicate
from autoreference.models import ReferenceCandidate, SearchRequest
from autoreference.providers.base import ProviderError
from autoreference.providers.crossref import CrossrefProvider
from autoreference.providers.openalex import OpenAlexProvider
from autoreference.service import SearchService, heuristic_assessment

FIXTURES = Path(__file__).with_name("fixtures")


def _fixture(name: str) -> dict[str, object]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_doi_normalization_extracts_resolver_urls_and_rejects_invalid_values() -> None:
    normalized = ReferenceCandidate(
        source="fixture",
        title="Known paper",
        doi="https://DX.DOI.ORG/10.1038/NATURE14539).",
    )
    invalid = ReferenceCandidate(source="fixture", title="Unknown paper", doi="10.1/not-a-doi")

    assert normalized.doi == "10.1038/nature14539"
    assert invalid.doi is None
    assert ReferenceCandidate(source="test", title="A", doi="10.1234/a(b)").doi == "10.1234/a(b)"


async def _crossref_candidate() -> ReferenceCandidate:
    payload = _fixture("crossref_deep_learning.json")
    provider = CrossrefProvider(
        headers={}, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    )
    try:
        return (await provider.search("Deep learning LeCun Bengio Hinton", 1))[0]
    finally:
        await provider.close()


async def _openalex_candidate() -> ReferenceCandidate:
    payload = _fixture("openalex_deep_learning.json")
    provider = OpenAlexProvider(
        headers={}, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    )
    try:
        return (await provider.search("Deep learning LeCun Bengio Hinton", 1))[0]
    finally:
        await provider.close()


async def test_public_fixture_deduplicates_and_preserves_richer_metadata() -> None:
    crossref = await _crossref_candidate()
    openalex = await _openalex_candidate()
    merged = deduplicate([crossref, openalex])

    assert len(merged) == 1
    assert merged[0].source == "crossref+openalex"
    assert merged[0].sources == ["crossref", "openalex"]
    assert merged[0].metadata_status == "unverified"
    assert merged[0].doi == "10.1038/nature14539"
    assert merged[0].abstract.startswith("Deep learning discovers")
    assert merged[0].authors == ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"]


async def test_exact_title_deduplicates_when_one_source_omits_doi() -> None:
    crossref = await _crossref_candidate()
    openalex = (await _openalex_candidate()).model_copy(update={"doi": None})
    merged = deduplicate([crossref, openalex])

    assert len(merged) == 1
    assert merged[0].doi == "10.1038/nature14539"
    assert merged[0].source == "crossref+openalex"


def test_same_title_with_distinct_years_and_dois_stays_separate() -> None:
    first = ReferenceCandidate(
        source="fixture-a", title="Annual review", year=2020, doi="10.1000/review.2020"
    )
    second = ReferenceCandidate(
        source="fixture-b", title="Annual Review", year=2021, doi="10.1000/review.2021"
    )

    assert len(deduplicate([first, second])) == 2
    assert len(deduplicate([first, second.model_copy(update={"year": first.year})])) == 2


async def test_fixed_public_match_ranks_above_unrelated_candidate_but_stays_unverified() -> None:
    matching = await _crossref_candidate()
    unrelated = ReferenceCandidate(
        source="fixture",
        title="Coastal wetland restoration under changing tides",
        authors=["A. Example"],
        year=2020,
        abstract="A field study of salt marsh vegetation and tidal hydrology.",
    )
    claim = "Deep learning by LeCun, Bengio, and Hinton in Nature (2015)"

    matching_assessment = heuristic_assessment(claim, matching)
    unrelated_assessment = heuristic_assessment(claim, unrelated)

    assert matching_assessment.relevance_score >= 80
    assert unrelated_assessment.relevance_score < 20
    assert matching_assessment.can_cite is False
    assert unrelated_assessment.can_cite is False
    assert "does not prove" in matching_assessment.reason


async def test_public_fixture_doi_and_bibtex_output() -> None:
    candidate = await _crossref_candidate()
    assert candidate.doi == "10.1038/nature14539"
    bibtex = export_bibtex([candidate])
    assert "@article" in bibtex
    assert "doi = {10.1038/nature14539}" in bibtex
    assert "author = {Yann LeCun and Yoshua Bengio and Geoffrey Hinton}" in bibtex


class OfflineProvider:
    name = "offline"

    async def search(self, query: str, limit: int) -> list[ReferenceCandidate]:
        raise ProviderError("fixture network unavailable")

    async def close(self) -> None:
        return None


async def test_all_sources_offline_returns_warning_instead_of_crashing() -> None:
    service = SearchService({"offline": OfflineProvider()})
    result = await service.search(
        SearchRequest(
            claim="A public test claim",
            sources=["offline"],
            max_results_per_source=1,
            use_llm=False,
        )
    )

    assert result.candidates == []
    assert result.llm_used is False
    assert result.warnings == ["fixture network unavailable"]
