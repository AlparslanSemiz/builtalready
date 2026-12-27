"""License conditions: GitHub's license field decides them, and nothing else."""

import pytest

from builtalready.core.judgment import github_facts, judging
from builtalready.core.need import defaults

ALLOW, REFUSE = "licensed under MIT", "licensed under GPL"


@pytest.mark.parametrize(
    ("text", "kind", "license_", "state"),
    [
        (ALLOW, "must", "BSL-1.0", "violated"),  # a known license outside the list
        (ALLOW, "must", "CC-BY-4.0", "violated"),
        (ALLOW, "must", "Artistic-2.0", "violated"),
        (ALLOW, "must", "NOASSERTION", "unknown"),  # GitHub does not know it: open
        (ALLOW, "must", "none", "unknown"),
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


MIT_SENTENCE = "This project is released under the MIT license."
AGPL_SENTENCE = "This project is licensed under the AGPL-3.0 license."
TWO_LICENSES = "Dependencies use MIT license. This project uses AGPL-3.0 license."
EVIDENCE = {  # the quote the judge gives, the state it claims, the candidate's topics
    "no-quote": (None, None, []),
    "short-quote": ("MIT license", "met", []),
    "mit-sentence": (MIT_SENTENCE, "met", []),
    "agpl-sentence": (AGPL_SENTENCE, "violated", []),
    "two-licenses": (TWO_LICENSES, "met", []),
    "topic": (None, None, ["apache-license", "license"]),
}
GITHUB = {
    **{"MIT": "met", "NOASSERTION": "unknown", None: "unknown"},
    **dict.fromkeys(["Apache-2.0", "GPL-3.0", "AGPL-3.0", "MPL-2.0", "BSL-1.0"], "violated"),
}


def _states(conditions, license_, evidence):
    quote, claimed, topics = evidence
    readme = f"Intro. {MIT_SENTENCE} {AGPL_SENTENCE} {TWO_LICENSES} MIT license. More text."
    candidate = {"name": "o/a", "description": "", "readme_intro": readme, "topics": topics}
    candidate |= {"license": license_} if license_ else {}
    checks = [{"c": i, "s": claimed, "q": quote} for i in range(1, len(conditions) + 1) if quote]
    return judging.proven(candidate, conditions, checks)


@pytest.mark.parametrize("evidence", EVIDENCE.values(), ids=EVIDENCE.keys())
@pytest.mark.parametrize(("license_", "state"), GITHUB.items())
def test_only_githubs_license_field_decides_a_license_condition(license_, state, evidence):
    conditions = [{"kind": "must", "text": "MIT license", "origin": "stated"}]
    assert _states(conditions, license_, evidence)[1] == state


@pytest.mark.parametrize("evidence", EVIDENCE.values(), ids=EVIDENCE.keys())
@pytest.mark.parametrize("license_", ["NOASSERTION", None])
def test_an_unknown_license_leaves_every_license_condition_open(license_, evidence):
    """Typed and configured conditions alike: open, and the candidate is not eliminated."""
    conditions = [
        {"kind": "job", "text": "check links", "origin": "stated"},
        {"kind": "must", "text": "permissive license", "origin": "stated"},
        {"kind": "must", "text": "not GPL", "origin": "stated"},
        {"kind": "must", "text": defaults.license_condition(["MIT", "Apache"]), "origin": "stated"},
        {"kind": "must_not", "text": defaults.license_condition(["GPL"]), "origin": "stated"},
    ]
    states = _states(conditions, license_, evidence)
    assert [states[i] for i in range(2, 6)] == ["unknown"] * 4
    assert judging.label(conditions, states)[0] != "eliminated"


@pytest.mark.parametrize(
    ("text", "kind"), [("not open source", "must"), ("not closed source", "must_not")]
)
def test_a_negated_open_source_condition_is_not_met_by_an_open_license(text, kind):
    assert github_facts.license_state(text, kind, "MIT") != "met"
    assert github_facts.license_state("open source", "must", "MIT") == "met"
    assert github_facts.license_state("closed source", "must_not", "MIT") == "met"


@pytest.mark.parametrize(
    ("text", "license_", "state"),
    [
        ("Apache-2.0 license", "Apache-2.0", "met"),
        ("Apache License 2.0", "Apache-2.0", "met"),
        ("Apache 2 licensed", "APACHE-2.0 (package record)", "met"),
        ("Apache-2.0 license", "Apache-1.1", "violated"),
        ("Apache license", "Apache-1.1", "met"),  # no version named: the family
        ("GPLv3", "GPL-3.0", "met"),
        ("GPL-3.0 license", "GPL-2.0", "violated"),
        ("GPL-3.0 license", "GPL-2.0-or-later", "unknown"),  # may be used under version 3
        ("GPL-2.0 license", "LGPL-2.0", "violated"),
        ("LGPL-2.1 license", "LGPL-3.0", "violated"),
        ("GPL-2.0-only license", "GPL-2.0", "unknown"),  # GitHub does not say "only"
        ("GPL-2.0-only license", "GPL-2.0-only", "met"),
        ("GPL-2.0-only license", "GPL-3.0", "violated"),
        ("GPL-2.0-or-later license", "GPL-3.0", "unknown"),
        ("GPL-2.0 or later license", "GPL-1.0", "violated"),
        ("BSD-3-Clause license", "BSD-3-Clause", "met"),
        ("3-clause BSD license", "BSD-3-Clause", "met"),
        ("BSD 3-Clause license", "BSD-2-Clause", "violated"),
        ("BSD-3-Clause license", "BSD-3-Clause-Clear", "unknown"),
        ("BSD license", "BSD-3-Clause-Clear", "met"),
        ("MIT or Apache-2.0 license", "Apache-2.0", "met"),
        ("MIT or Apache-2.0 license", "MIT OR Apache-2.0", "met"),
        ("MIT license", "MIT AND GPL-3.0", "unknown"),
        ("MIT AND Apache-2.0 license", "MIT", "unknown"),
    ],
)
def test_a_named_version_must_be_the_same(text, license_, state):
    assert github_facts.license_state(text, "must", license_) == state
    refused = {"met": "violated", "violated": "met", "unknown": "unknown"}[state]
    assert github_facts.license_state(text, "must_not", license_) == refused


def test_a_choice_of_licenses_meets_a_wish_but_leaves_a_refusal_open():
    choice = "MIT OR GPL-3.0 (package record)"
    assert github_facts.license_state("MIT license", "must", choice) == "met"
    assert github_facts.license_state("GPL license", "must_not", choice) == "unknown"


@pytest.mark.parametrize(
    ("kind", "text", "count", "state"),
    [
        ("must", "no runtime dependencies", 0, "met"),
        ("must", "zero dependencies", 3, "violated"),
        ("must_not", "requires runtime dependencies", 0, "met"),
        ("must_not", "requires Redis", 0, None),
        ("must", "no dependencies", None, None),
    ],
)
def test_the_registry_decides_about_dependencies(kind, text, count, state):
    row = {} if count is None else {"runtime_dependencies": ["left-pad"] * count}
    condition = {"kind": kind, "text": text}
    assert github_facts.dependencies_state(condition, row) == state


@pytest.mark.parametrize(
    ("text", "names", "state", "note"),
    [
        ("requires PyTorch", ["torch"], "violated", ""),
        ("requires Redis", ["ioredis"], "suspect", ""),  # only the client
        ("requires PyTorch", ["regex"], None, " (its package does not install it)"),
        ("requires a database", None, None, ""),
    ],
)
def test_the_package_tells_what_it_installs(text, names, state, note):
    row = {} if names is None else {"runtime_dependencies": names}
    assert github_facts.dependencies_state({"kind": "must_not", "text": text}, row) == state
    assert github_facts.dependency_note(f"not: {text}", row) == note


def test_written_in_another_language_is_doubtful():
    assert github_facts.written_state("written in Go", "Rust") == "suspect"
    assert github_facts.written_state("written in Go", "Go") == "met"
    assert github_facts.written_state("written in Go", "HTML") is None
