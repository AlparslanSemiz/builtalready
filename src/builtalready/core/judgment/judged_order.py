"""The order of the candidates after the judge (pure; used by `verdict`)."""

from datetime import date

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.output_types import Label

# name → (label, number of open conditions). Open are stated musts without proof, stated
# conditions that are suspect or in conflict, and those the judge disputes (`verdict._standing`).
Standing = dict[str, tuple[Label, int]]

RANK: dict[Label, int] = {"fit": 0, "job_proven": 1, "partial": 2, "unknown": 3,
                          "assumption_violated": 4, "eliminated": 6}  # fmt: skip
OUTSIDE = 5  # rank of candidates that the judge was not asked about
ESTABLISHED = 3  # well-used tools with one open condition that go before neglected ones that fit


def rank_all(
    candidates: list[Candidate],
    standing: Standing,
    in_pool: set[str],
    today: date,
) -> list[Candidate]:
    """Return the candidates in this order: fit, job proven, partial, unknown (and pool candidates
    the judge skipped), assumption violated, outside the pool, eliminated.

    - Among those that do the job, fewer open conditions (`Standing`) come first.
    - Among those that fit, neglected tools (`quality.is_neglected`) come last.
    - Among equals, a tool that does the whole job (`match` of the relevance check) comes before
      one that does a part, and that before one that does not help; else the old order stays.
    - Some well-used tools go before neglected ones that fit (`_established_first`)."""

    def place(candidate: Candidate) -> tuple[int, int]:
        # a candidate that the judge skipped counts as unproven
        label, open_conditions = standing.get(candidate["name"], ("unknown", 0))
        if label != "eliminated" and candidate["name"] not in in_pool:
            return (OUTSIDE, 0)
        if label == "fit":
            return (RANK[label], quality.is_neglected(candidate, today))
        return (RANK[label], open_conditions if label == "job_proven" else 0)

    helps = {"part": 1, "no": 2}
    ranked = sorted(
        candidates, key=lambda tool: (*place(tool), helps.get(tool.get("match", ""), 0))
    )
    return _established_first(ranked, [place(candidate) for candidate in ranked], today)


def _established_first(
    ranked: list[Candidate], places: list[tuple[int, int]], today: date
) -> list[Candidate]:
    """Move up to `ESTABLISHED` well-used tools with at most one open condition before the first
    neglected one that fits: a complete README and nine stars do not beat a tool that thousands
    rely on. `places` holds the sort place of each of `ranked`."""
    neglected_fit = (RANK["fit"], 1)
    if neglected_fit not in places:
        return ranked
    first_neglected = places.index(neglected_fit)
    established = [
        candidate
        for candidate, place in zip(ranked, places, strict=True)
        if (RANK["job_proven"], 0) <= place <= (RANK["job_proven"], 1)
        and quality.is_established(candidate, today)
    ][:ESTABLISHED]
    moved = {candidate["name"] for candidate in established}
    rest = [tool for tool in ranked[first_neglected:] if tool["name"] not in moved]
    return ranked[:first_neglected] + established + rest
