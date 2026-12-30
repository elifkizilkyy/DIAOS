"""
The interface between extraction/matching (#21, #22, #23) and the source clients (#15, #16), as
agreed in issue #15.

The source clients ask each literature source about one reference and return what the source
answered. They never decide whether a candidate is the right paper; the match check (#22) does.

The line that matters most: a source that answered with no records (`answered`, `records == []`)
is evidence for `not_found`; a source that could not answer (`failed`) only supports
`could_not_verify` (REQ-F-04). An empty or cut-off body caused by an error counts as `failed`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Source = Literal["arxiv", "openalex", "crossref", "dblp"]

# answered: the source replied; `records` may be empty ("the source knows no such paper").
# failed:   the source could not be asked, after all retries (see ErrorType).
# skipped:  the source was not asked; `error` says why (e.g. nothing to search for).
Status = Literal["answered", "failed", "skipped"]

# Fixed error types, so the evaluation (#26) can count failures per fault scenario.
# timeout, rate_limited, server_error, unreachable and bad_response are retried;
# bad_request is not (the same request fails the same way), and neither is blocked (the source
# turns automated clients away, e.g. with a bot-protection page; retrying cannot get past it).
ErrorType = Literal["timeout", "rate_limited", "server_error", "unreachable", "bad_response", "bad_request", "blocked"]
RETRYABLE_ERROR_TYPES = ("timeout", "rate_limited", "server_error", "unreachable", "bad_response")


@dataclass
class ReferenceQuery:
    """One reference and everything extraction knows about it."""

    reference_id: str  # stable within the paper, e.g. "b12"
    raw_text: str  # the reference as printed
    doi: str | None = None  # normalised: lower case, no https://doi.org/
    arxiv_id: str | None = None  # "2301.00398" or "hep-th/9901001", no version
    pmid: str | None = None
    title: str | None = None
    author_surnames: list[str] = field(default_factory=list)  # in order; may be empty
    year: int | None = None  # may be wrong (GROBID year bug): never filter on it
    venue: str | None = None


@dataclass
class SourceRecord:
    """One candidate paper as a source describes it."""

    source: Source
    source_id: str  # the source's own id (Crossref: the DOI)
    title: str | None
    authors: list[str]  # surnames, in order
    year: int | None
    doi: str | None
    arxiv_id: str | None
    venue: str | None
    url: str | None
    raw: dict[str, Any]  # the source's record, unchanged: the evidence (REQ-F-08)


@dataclass
class SourceOutcome:
    """What one source answered for one question about a reference."""

    source: Source
    query: str  # what was asked, e.g. "doi:10.1038/nature14539"
    status: Status
    records: list[SourceRecord] = field(default_factory=list)  # [] with "answered" = none found
    error_type: ErrorType | None = None  # when failed
    error: str | None = None  # when failed or skipped: the reason in words


@dataclass
class LookupResult:
    """Everything the sources answered about one reference."""

    reference_id: str
    outcomes: list[SourceOutcome]


def normalise_doi(doi: str | None) -> str | None:
    """Lower case, without a resolver prefix or "doi:"; None stays None."""
    if not doi:
        return None
    value = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return value.strip() or None
