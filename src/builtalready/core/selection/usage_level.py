"""How much a tool is used, as one number from 0 to 1 (pure).

Usage is on a log scale per ecosystem: log10(value) / log10(cap), at most 1. A cap is the level of
a source's most used items (monthly downloads: npm ≈ 3·10⁹, PyPI ≈ 10⁹, crates ≈ 3·10⁷; stars ≈
3·10⁵; Homebrew 30-day installs ≈ 5·10⁵; dependents ≈ 10⁵). The strongest evidence counts, so
missing data is no penalty and inflated npm downloads do not push a Go tool down."""

import math

from builtalready.core.candidate_rows import Candidate

# weight in the score (`ranking.score`); with 4, 10k vs 100k stars (0.73 vs 0.91) was under 0.7
# points, below the noise
USAGE_WEIGHT = 8
CAP = {"npm": 9.5, "pypi": 9.0, "cargo": 7.5, "stars": 5.5, "brew": 5.7, "dependents": 5.0}


def log_scale(value: object) -> float:
    """Return log10(1 + value) of a positive whole number, else 0 (unknown)."""
    return math.log10(1 + value) if isinstance(value, int) and value > 0 else 0.0


def usage(candidate: Candidate) -> float:
    """Return the strongest usage evidence, 0-1: stars, downloads, dependents, Homebrew installs."""
    signals = [
        ("stars", candidate["stars"]),
        (candidate.get("ecosystem") or "npm", candidate.get("monthly_downloads")),
        ("dependents", candidate.get("dependents")),
        ("brew", candidate.get("brew_installs")),
    ]
    return min(1.0, max(log_scale(value) / CAP.get(kind, CAP["npm"]) for kind, value in signals))
