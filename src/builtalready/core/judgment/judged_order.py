"""The order of the candidates after the judge (pure; used by `verdict`)."""

from datetime import date

from builtalready.core import quality
from builtalready.core.candidate_rows import Candidate

RANK = {"fit": 0, "job_proven": 1, "partial": 2, "unknown": 3, "": 3, "assumption_violated": 4,
        "eliminated": 6}  # fmt: skip
OUTSIDE = 5  # rank of candidates that the judge was not asked about
ESTABLISHED = 3  # well-used tools with one open condition that go before neglected ones that fit


def rank_all(
    candidates: list[Candidate],
    standing: dict[str, tuple[str, int]],
    in_pool: set[str],
    today: date,
) -> list[Candidate]:
    """Order by `standing` (name -> label, number of stated musts without proof): fit, job proven,
    partial, unknown (and pool candidates the judge skipped), assumption violated; then
    candidates outside the pool; eliminated last. Among those that do the job, fewer open musts
    come first; among those that fit, neglected tools (`quality.is_neglected`) come last. Among
    equals a tool that does the whole job (`match` of the relevance check) comes before one that
    does a part; else the old order stays. Some well-used tools go before neglected ones that fit
    (`_established_first`)."""

    def place(candidate: Candidate) -> tuple[int, int]:
        label, open_musts = standing.get(candidate["name"], ("", 0))
        if label != "eliminated" and candidate["name"] not in in_pool:
            return (OUTSIDE, 0)
        if label == "fit":
            return (RANK[label], quality.is_neglected(candidate, today))
        return (RANK[label], open_musts if label == "job_proven" else 0)

    ranked = sorted(candidates, key=lambda tool: (*place(tool), tool.get("match") == "part"))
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
