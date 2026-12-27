"""What speaks against the first tool of a quick search when it is compared with the others that do
the job, or when its own dates are read (pure; used by `view.brief`)."""

from builtalready.core.candidate import Candidate
from builtalready.core.judgment.verdict import BURST
from builtalready.core.releases import as_date
from builtalready.core.wording import counted

NEW = 180  # days
PRECISE_STARS = 200
LARGE, MUCH_LESS = 1_000_000, 50  # downloads a month of the next tool; times as many
KNOWN, LESS_KNOWN = 1_000, 10  # stars of the next tool; times as many
OBSCURE_STARS, OBSCURE_USES = 100, 20_000  # fewer than both: hardly anybody uses it
SHOWN = 10  # rows that the first one is compared with


def doubts(helpful: list[Candidate]) -> list[str]:
    """What to look at before the first of these is taken."""
    return [*_far_less_used(helpful), *short_lived(helpful[0])] if helpful else []


def is_new_and_unknown(first: Candidate, others: list[Candidate]) -> bool:
    """Is the work on it some months old and far less known than another tool for the job? Its text
    can fit best, but it is no first advice (80 stars before Uptime Kuma)."""
    created, pushed = as_date(first.get("created")), as_date(first.get("last_push"))
    is_new = created is not None and pushed is not None and (pushed - created).days < NEW
    return is_new and bool(_far_less_known(first, others))


def is_obscure(first: Candidate, others: list[Candidate]) -> bool:
    """Does hardly anybody use it, while another tool whose texts name the whole need is used far
    more? A limiter with 53 stars stood before `limits`, 40 million downloads a month."""
    return _is_little_known(first) and any(
        _is_known_better(row, first) and not row.get("not_named") for row in others[:SHOWN]
    )


def is_less_precise(first: Candidate, others: list[Candidate]) -> bool:
    """Do its texts name less of the need than the description of another solid tool? For "date
    range picker" react-spectrum, a whole design system, stood before react-daterange-picker."""
    missing = first.get("not_named") or []
    return bool(missing) and any(
        "not_named" not in row
        and isinstance(stars := row.get("stars"), int)
        and stars >= PRECISE_STARS
        and all(word.lower() in _about(row) for word in missing)
        for row in others[:SHOWN]
    )


def _about(row: Candidate) -> str:
    return f"{row['name']} {row.get('description') or ''}".lower()


def short_lived(row: Candidate) -> list[str]:
    """A line if all changes of the repository lie within its first days: a try-out, or so new
    that nobody has lived with it."""
    created, pushed = as_date(row.get("created")), as_date(row.get("last_push"))
    if not created or not pushed or not 0 <= (days := (pushed - created).days) < BURST:
        return []
    return [f"all its changes were made within {counted(days + 1, 'day')} ({created} to {pushed})"]


def _far_less_used(helpful: list[Candidate]) -> list[str]:
    """A line if the first tool has a small part of the use of another one that does the job: it
    fits the words of the need better, but it can be a thin layer over the other (retryhttp and
    tenacity) or hardly known (13 stars before jsdiff)."""
    if not helpful:
        return []
    first, others = helpful[0], helpful[1:SHOWN]
    better = [row for row in others if _is_known_better(row, first)]
    if not better:
        return _far_less_known(first, others)
    most = max(better, key=lambda row: row.get("monthly_downloads") or 0)
    return [f"far less used than {most['name']} ({_count(most)}): does it do more than that one?"]


def _is_known_better(other: Candidate, first: Candidate) -> bool:
    stars, more = first.get("stars"), other.get("stars")
    if not isinstance(stars, int) or not isinstance(more, int) or stars >= more:
        return False  # known better: uppy has fewer downloads than its part tus-js-client
    few, many = first.get("monthly_downloads"), other.get("monthly_downloads")
    return few is not None and many is not None and many >= LARGE and few * MUCH_LESS <= many


def _count(row: Candidate) -> str:
    """Its downloads as the reason to compare."""
    return f"{row.get('monthly_downloads') or 0:,} downloads/month"


def _far_less_known(first: Candidate, others: list[Candidate]) -> list[str]:
    """The same by stars, for tools without a count of downloads (services, Go programs)."""
    stars = first.get("stars")
    if not isinstance(stars, int) or first.get("monthly_downloads") is not None:
        return []
    known = [(more, row["name"]) for row in others if isinstance(more := row.get("stars"), int)]
    most, name = max(known, default=(0, ""))
    if most < max(KNOWN, stars * LESS_KNOWN):
        return []
    return [f"far less known than {name} ({most:,} stars): does it do more than that one?"]


def better_known_parts(first: Candidate, rows: list[Candidate]) -> list[str]:
    """A line if hardly anybody uses the first tool, while far better known ones do a part of the
    job: a program with 43 stars, last released in 2020, stood alone before tabula and camelot."""
    if not _is_little_known(first):
        return []
    least = max(KNOWN, int(first.get("stars") or 0) * LESS_KNOWN)
    known = [
        row["name"]
        for row in rows[:SHOWN]
        if row.get("match") == "part"
        and not row.get("archived")
        and isinstance(stars := row.get("stars"), int)
        and stars >= least
    ]
    names = " and ".join(known[:2])
    return [f"hardly known; far better known for a part of the job: {names}"] if known else []


def _is_little_known(row: Candidate) -> bool:
    stars, uses = row.get("stars"), row.get("monthly_downloads") or 0
    return isinstance(stars, int) and stars < OBSCURE_STARS and uses < OBSCURE_USES
