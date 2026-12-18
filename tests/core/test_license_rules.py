"""License conditions: GitHub's license field first, else a quote that names the license."""

import pytest

from builtalready.core import defaults, github_facts, judging

ALLOW, REFUSE = "licensed under MIT", "licensed under GPL"


@pytest.mark.parametrize(
    ("text", "kind", "license_", "state"),
    [
        (ALLOW, "must", "BSL-1.0", "violated"),  # a known license outside the list
        (ALLOW, "must", "CC-BY-4.0", "violated"),
        (ALLOW, "must", "Artistic-2.0", "violated"),
        (ALLOW, "must", "NOASSERTION", None),  # GitHub does not know it: only a quote decides
        (ALLOW, "must", "none", None),
        (ALLOW, "must", "MIT-0", "met"),  # the MIT family
        ("licensed under GPL", "must", "AGPL-3.0", "violated"),  # allowing GPL is not AGPL
        (REFUSE, "must_not", "AGPL-3.0", "violated"),  # refusing GPL refuses AGPL
        (REFUSE, "must_not", "BSL-1.0", "met"),
        ("not GPL licensed", "must", "AGPL-3.0", "violated"),
    ],
)
def test_github_license_decides_a_license_condition(text, kind, license_, state):
    assert github_facts.license_state(text, kind, license_) == state


@pytest.mark.parametrize(
    "name", [name for name in defaults.LICENSES.values() if name not in ("permissive", "copyleft")]
)
def test_every_accepted_license_name_decides_exactly_its_own_family(name):
    text = defaults.license_condition([name])
    assert github_facts.license_state(text, "must", name) == "met"
    other = "Zlib" if name != "Zlib" else "MIT"
    assert github_facts.license_state(text, "must", other) == "violated"


def _states(text, kind, quote, readme):
    conditions = [{"kind": kind, "text": text, "origin": "stated"}]
    candidate = {"name": "o/a", "description": "", "readme_intro": readme, "license": "NOASSERTION"}
    return judging.proven(candidate, conditions, [{"c": 1, "s": "met", "q": quote}])[1]


@pytest.mark.parametrize(
    ("text", "kind", "quote", "state"),
    [
        (ALLOW, "must", "licensed under the AGPL-3.0 license", "violated"),  # names another one
        (ALLOW, "must", "released under the MIT license", "met"),
        (REFUSE, "must_not", "no GPL code is used", "unknown"),  # a negated quote decides nothing
        (ALLOW, "must", "see the license file", "unknown"),  # names no license
    ],
)
def test_a_quote_proves_a_license_condition_only_by_naming_the_license(text, kind, quote, state):
    readme = f"Intro. {quote}. More text."
    assert _states(text, kind, quote, readme) == state
