"""Evidence rules (pure): quotes only from description and README on word boundaries; 3 words or
15 letters; "..." parts of 2+ words in order; no negated matches; language from GitHub."""

import pytest

from builtalready.core.judgment import evidence, github_facts, judging, topic_proof, verdict
from builtalready.core.need import spec_rules
from tests import factories

README = (
    "No Docker required. It doesn't need Node at all. Sends alerts to Matrix rooms and "
    "email, written for small teams."
)
TOKENS = evidence.text("A self-hosted uptime monitor.", README)


def test_quote_needs_enough_words_on_word_boundaries():
    assert not evidence.is_valid("sta", TOKENS)  # part of a word, short
    assert not evidence.is_valid("uptime monitor", TOKENS)  # 2 words, 13 letters
    assert evidence.is_valid("self-hosted uptime monitor", TOKENS)
    assert evidence.is_valid("Sends alerts to", TOKENS)
    assert not evidence.is_valid("Matrix rooms", TOKENS)  # 2 words, 11 letters
    assert not evidence.is_valid("trix rooms and", TOKENS)  # starts inside a word
    single = evidence.text("", "a notificationsystem, notification system")
    # one word is never enough, however long
    assert not evidence.is_valid("notificationsystem", single)
    assert evidence.is_valid("notification system", single)  # 2 words, 18 letters


def test_ellipsis_parts_must_be_in_order_and_at_least_two_words():
    assert evidence.is_valid("Sends alerts ... small teams", TOKENS)
    assert not evidence.is_valid("small teams ... Sends alerts", TOKENS)  # wrong order
    assert not evidence.is_valid("Sends alerts to ... teams", TOKENS)  # one-word part


def test_negated_match_is_no_proof_but_a_quote_with_the_negation_is():
    assert not evidence.is_valid("Docker required", TOKENS) and not evidence.is_valid(
        "Docker required.", TOKENS
    )
    assert evidence.is_valid("No Docker required", TOKENS)
    assert not evidence.is_valid("need Node at all", TOKENS)  # doesn't → not
    assert evidence.is_valid("doesn't need Node", TOKENS)


SPEC = spec_rules.empty() | {
    "job": "Monitor uptime of HTTP endpoints",
    "must": [{"text": "sends notifications to Matrix", "origin": "stated"}],
    "must_not": [{"text": "requires Docker", "origin": "stated"}],
}
CONDITION = [
    judging.job_condition(SPEC, "x", job_assumed=False),
    *spec_rules.conditions(SPEC),
]  # C1 job, C2 must, C3 must_not


def _candidate(description="", readme="", language="", topics=(), *, name="o/x", **extra):
    """A candidate row with what the judge reads."""
    return factories.candidate(
        name,
        description=description,
        topics=list(topics),
        language=language,
        judge_readme=readme,
        **extra,
    )


def _direction(readme, c, s, q, *, name="o/x"):
    candidate = {"name": name, "description": "", "judge_readme": readme}
    return judging.proven(candidate, CONDITION, [{"c": c, "s": s, "q": q}])[c]


def test_quote_direction_follows_the_table():
    """Review finding: "Docker is not required" counted as a violation and "Does not support
    Matrix" as met; the direction rule is `evidence.directed`."""
    absent = "Docker is not required. It does not support Matrix rooms."
    assert _direction(absent, 3, "violated", "Docker is not required") == "unknown"
    assert _direction(absent, 3, "met", "Docker is not required") == "met"
    assert _direction(absent, 2, "met", "does not support Matrix") == "unknown"
    assert _direction(absent, 2, "violated", "does not support Matrix") == "violated"
    existing = "Sends notifications to Matrix rooms. The server requires Docker to run."
    assert _direction(existing, 2, "met", "Sends notifications to Matrix") == "met"
    assert _direction(existing, 3, "violated", "server requires Docker") == "violated"
    assert _direction(existing, 3, "met", "server requires Docker") == "unknown"  # no negation
    assert _direction(existing, 2, "violated", "Sends notifications to Matrix") == "unknown"


def test_unrelated_quote_cannot_eliminate_a_rival():
    """Even if a hostile README makes the judge say "violated" with unrelated words from a rival's
    text, the state stays unknown when the quote lacks the condition's meaningful word (4+
    letters, stem-tolerant)."""
    rival = "Fast and portable uptime monitor. Not tested on Windows."
    assert _direction(rival, 3, "violated", "Fast and portable") == "unknown"
    assert _direction(rival, 2, "violated", "Not tested on Windows") == "unknown"
    assert _direction("Needs a Docker host.", 3, "violated", "Needs a Docker host") == "violated"
    quote = "Notification to Matrix is not possible"
    assert _direction(quote + ".", 2, "violated", quote) == "violated"
    stem = "A dockerized host is mandatory."  # Docker ~ dockerized (stem tolerance)
    assert _direction(stem, 3, "violated", "dockerized host is mandatory") == "violated"
    only_predicate = "A container runtime is required."  # shares "required", no Docker
    assert _direction(only_predicate, 3, "violated", "container runtime is required") == "unknown"
    filler = {"kind": "must_not", "text": "integration with Slack"}  # "with" has no meaning
    tokens = evidence.text("", "It plays well with others.")
    assert not evidence.directed(
        filler, {"s": "violated", "q": "plays well with others"}, tokens, "o/x"
    )


def test_job_violation_only_demotes_and_does_not_eliminate():
    state = {1: "violated", 2: "unknown", 3: "unknown"}
    assert judging.label(CONDITION, state)[0] == "assumption_violated"
    assert (
        not evidence.eliminates("job")
        and evidence.eliminates("must")
        and evidence.eliminates("must_not")
    )
    other_tool = "It is a static site generator."
    assert _direction(other_tool, 1, "violated", "a static site generator") == "violated"


def test_negation_words_and_window():
    quote = "requires Docker at all"  # the negation is two words before
    assert _direction("It never really requires Docker at all.", 3, "violated", quote) == "unknown"
    assert (
        _direction("Runs without the Docker daemon.", 3, "violated", "the Docker daemon")
        == "unknown"
    )
    assert _direction("No longer requires Docker.", 3, "violated", "requires Docker") == "unknown"
    free = "A Docker-free single binary."
    assert _direction(free, 3, "met", "Docker-free single binary") == "met"
    assert _direction(free, 3, "violated", "Docker-free single binary") == "unknown"
    assert _direction("Free of any Docker daemon.", 3, "met", "Free of any Docker") == "met"
    for negated in ("Neither Docker nor Podman required", "None of Docker is required"):
        assert _direction(negated + ".", 3, "met", negated) == "met"
    both = "Not only Slack but also Matrix rooms get notifications."
    assert _direction(both, 2, "met", "Not only Slack but also Matrix rooms") == "met"


def test_turkish_negations_count():
    """Turkish READMEs: "gerektirmez" (does not require), "desteklemez" (does not support),
    "olmadan" (without)."""
    no_docker = "Docker kurulumu gerektirmez"
    assert _direction(no_docker + ".", 3, "met", no_docker) == "met"
    no_matrix = "Matrix bildirimi desteklemez"
    assert _direction(no_matrix + ".", 2, "violated", no_matrix) == "violated"
    assert _direction("Docker olmadan kurulur.", 3, "met", "Docker olmadan kurulur") == "met"


def test_name_alone_is_no_proof_and_cjk_uses_substrings():
    title = "uptime kuma monitor. A tool that sends alerts."
    name = "louislam/uptime-kuma-monitor"
    assert _direction(title, 1, "met", "uptime kuma monitor", name=name) == "unknown"
    cjk = "本工具支持Matrix通知和邮件。"
    assert _direction(cjk, 2, "met", "支持Matrix通知") == "met"  # no word boundaries
    assert _direction(cjk, 2, "met", "支持M") == "unknown"  # shorter than 6 letters
    assert _direction(cjk, 2, "met", "支持Slack通知") == "unknown"


def test_name_and_topics_are_no_proof_and_a_quote_cannot_span_description_and_readme():
    candidate = _candidate(
        "a tool", "hello world", "Go", ["uptime", "monitor"], name="o/uptime-monitor-tool"
    )
    condition = [{"kind": "job", "text": "uptime monitor", "origin": "stated"}]
    check = [{"c": 1, "s": "met", "q": "uptime monitor tool"}]
    assert judging.proven(candidate, condition, check) == {1: "unknown"}
    assert not evidence.is_valid("a tool hello world", evidence.text("a tool", "hello world"))


def test_language_condition_uses_github_language_only_for_met_and_matches_aliases():
    """Review finding: a Python linter written in Rust (ruff) was eliminated by the language rule.
    GitHub's `language` field only proves "met"; a mismatch stays "unknown" and eliminates
    nothing."""
    spec = spec_rules.empty() | {
        "job": "Lint Python code",
        "language": {"value": "Python", "origin": "stated"},
    }
    condition = [judging.job_condition(spec, "x", job_assumed=False), *spec_rules.conditions(spec)]
    description = "An extremely fast Python linter and code formatter, written in Rust."
    ruff = _candidate(description, language="Rust", name="astral-sh/ruff")
    claims = [
        {"c": 1, "s": "met", "q": "An extremely fast Python linter"},
        {"c": 2, "s": "violated", "q": "formatter, written in Rust"},
    ]
    state = judging.proven(ruff, condition, claims)
    assert state == {1: "met", 2: "unknown"} and judging.label(condition, state)[0] == "job_proven"
    assert judging.proven(ruff | {"language": "python"}, condition, claims)[2] == "met"
    assert judging.proven(ruff | {"language": "?"}, condition, claims)[2] == "unknown"
    aliases = (
        ("Golang", "Go"),
        ("Node.js", "TypeScript"),
        ("JavaScript", "TypeScript"),
        ("javascript", "Node.js"),
        ("Python", "Jupyter Notebook"),
        ("Bash", "Shell"),
    )
    for requested, language in aliases:
        assert github_facts.language_state(requested, language) == "met", (requested, language)
    assert (
        github_facts.language_state("Go", "Rust")
        == github_facts.language_state("TypeScript", "JavaScript")
        == github_facts.language_state("Python", "Shell")
        == "unknown"
    )


@pytest.mark.parametrize(
    ("quote", "state"),
    [("requires Go 1.22 or newer", "unknown"), ("requires Docker to run it", "violated")],
)
def test_exclusion_proof_must_name_the_excluded_thing(quote, state):
    """The shared word "requires" is no proof: the quote must name the excluded thing (Docker)."""
    condition = [{"kind": "must_not", "text": "requires Docker", "origin": "stated"}]
    candidate = _candidate(readme=f"A monitor. It {quote}.", language="Go")
    assert judging.proven(candidate, condition, [{"c": 1, "s": "violated", "q": quote}]) == {
        1: state
    }


@pytest.mark.parametrize(
    ("text", "kind", "license_", "state"),
    [
        ("AGPL licensed", "must_not", "AGPL-3.0", "violated"),
        ("AGPL licensed", "must_not", "MIT", "met"),
        ("GPL licensed", "must_not", "AGPL-3.0", "violated"),  # no GPL means no AGPL either
        ("GPLv3", "must_not", "GPL-3.0", "violated"),
        ("permissive license usable in closed-source product", "must", "BSD-3-CLAUSE", "met"),
        ("permissive license usable in closed-source product", "must", "GPL-3.0", "violated"),
        ("not GPL licensed", "must", "GPL-3.0", "violated"),
        ("not GPL licensed", "must", "Apache-2.0", "met"),
        ("copyleft license", "must_not", "LGPL-2.1", "violated"),
        ("MIT license", "must", "MIT", "met"),
        ("AGPL licensed", "must_not", "NOASSERTION", "unknown"),  # GitHub does not know it
        ("AGPL licensed", "must_not", "none", "unknown"),
        ("works with Apache and nginx", "must", "MIT", None),  # a server name, not a license
        ("transmits data", "must", "MIT", None),
    ],
)
def test_license_condition_comes_from_github_license(text, kind, license_, state):
    assert github_facts.license_state(text, kind, license_) == state


def test_license_condition_overrides_the_judge_and_eliminates():
    """An AGPL repository is eliminated under "not AGPL" even if the judge found nothing in the
    README."""
    condition = [
        {"kind": "job", "text": "pdf text", "origin": "stated"},
        {"kind": "must_not", "text": "AGPL licensed", "origin": "stated"},
    ]
    candidate = _candidate("PDF text extraction library.", language="Python", license="AGPL-3.0")
    check = [{"c": 1, "s": "met", "q": "PDF text extraction library"}]
    state = judging.proven(candidate, condition, check)
    assert state == {1: "met", 2: "violated"} and judging.label(condition, state)[0] == "eliminated"


@pytest.mark.parametrize(
    ("text", "language", "topics", "state"),
    [
        ("built with Electron", "TypeScript", ["electron", "macos"], "violated"),
        ("based on the Electron framework.", "JavaScript", ["electron"], "violated"),
        ("built with Electron", "Rust", ["tauri", "macos"], "unknown"),
        ("written in Python", "Python", ["typing"], "suspect"),  # pyright, ty: language misleads
        ("written in Python", "Rust", ["python", "typechecker"], "unknown"),  # a tool for Python
        ("built with Node.js", "JavaScript", [], "suspect"),
        ("written in C++", "C", [], "unknown"),
        ("requires Docker", "Go", ["docker"], "unknown"),  # the topic does not mean required
        ("cloud only", "Go", ["cloud"], "unknown"),
    ],
)
def test_build_exclusion_topic_eliminates_language_only_raises_suspicion(
    text, language, topics, state
):
    """Real run: when searching for "not Electron", an Electron app came first; its README does
    not say so, its topics do. The language field alone would eliminate the right tools (pyright,
    ty)."""
    assert github_facts.build_state(text, language, topics) == state


def test_build_violation_eliminates_the_candidate():
    condition = [
        {"kind": "job", "text": "screen recorder", "origin": "stated"},
        {"kind": "must_not", "text": "built with Electron", "origin": "stated"},
    ]
    candidate = _candidate("An open source screen recorder.", "", "TypeScript", ["electron"])
    state = judging.proven(
        candidate, condition, [{"c": 1, "s": "met", "q": "open source screen recorder"}]
    )
    assert judging.label(condition, state)[0] == "eliminated"


def test_suspect_language_blocks_use_without_eliminating_and_readme_proof_wins():
    condition = [
        {"kind": "job", "text": "type checker", "origin": "stated"},
        {"kind": "must_not", "text": "written in Python", "origin": "stated"},
    ]
    readme = "It is implemented in Rust, not written in Python."
    candidate = _candidate("A fast type checker.", readme, "Python", name="o/types")
    job_ = {"c": 1, "s": "met", "q": "a fast type checker"}
    state = judging.proven(candidate, condition, [job_])
    assert state[2] == evidence.SUSPECT and judging.label(condition, state)[0] == "job_proven"
    details = verdict.details("o/types", condition, state)
    assert details["verify"] == ["not: written in Python (GitHub's language field names it)"]
    state = judging.proven(
        candidate, condition, [job_, {"c": 2, "s": "met", "q": "not written in Python"}]
    )
    assert state[2] == "met" and judging.label(condition, state)[0] == "fit"


@pytest.mark.parametrize(
    ("text", "kind", "license_", "state"),
    [
        ("open source", "must", "MIT", "met"),  # even if the README does not say it (umami)
        ("open-source", "must", "AGPL-3.0", "met"),
        ("open source", "must", "NOASSERTION", None),
        ("open source", "must", "none", None),
        ("proprietary software", "must_not", "Apache-2.0", "met"),
        ("closed-source", "must_not", "none", None),
    ],
)
def test_open_source_condition_is_met_by_a_known_license(text, kind, license_, state):
    assert github_facts.license_state(text, kind, license_) == state


@pytest.mark.parametrize(
    ("text", "topics", "satisfies"),
    [
        ("runs on Linux", ["launcher", "linux", "qt"], True),
        ("Matrix notifications", ["matrix", "notification"], True),
        ("Matrix notifications", ["matrix"], False),  # half is not enough
        ("single binary", ["golang"], False),
        ("uses it", ["uses"], False),  # no meaningful word
    ],
)
def test_must_condition_is_met_by_github_topics(text, topics, satisfies):
    assert topic_proof.topic_satisfies(text, topics) is satisfies


def test_topic_proof_does_not_count_for_the_job_or_override_a_violation():
    condition = [
        {"kind": "job", "text": "linux launcher", "origin": "stated"},
        {"kind": "must", "text": "runs on Linux", "origin": "stated"},
    ]
    candidate = _candidate("Not available on Linux.", "", "C++", ["linux", "launcher"])
    assert judging.proven(candidate, condition, []) == {1: "unknown", 2: "met"}
    violation = [{"c": 2, "s": "violated", "q": "not available on linux"}]
    assert judging.proven(candidate, condition, violation)[2] == "violated"


@pytest.mark.parametrize(
    ("k", "state", "quote", "is_evidence"),
    [  # correct quotes a real run rejected, and counter-examples
        (("job", "web analytics"), "met", "self-hostable, cookie-free website analytics", True),
        (
            ("job", "web analytics"),
            "met",
            "web analytics without relying on external services",
            True,
        ),
        (("must", "cookieless tracking"), "met", "No cookies", True),
        (("must", "cookieless tracking"), "met", "It works without cookies", True),
        (("must", "cookieless tracking"), "met", "uses cookies to track visitors", False),
        (("must", "cookieless tracking"), "violated", "uses cookies to track visitors", True),
        (("must", "privacy-friendly"), "met", "privacy-friendly, and cookie-free analytics", True),
        (("must_not", "requires cookies"), "met", "completely cookie free", True),
        (("must_not", "requires cookies"), "violated", "completely cookie free", False),
        (("must_not", "no offline mode"), "violated", "has no offline mode", True),
        (("must", "runs on Linux"), "met", "not available on Linux yet", False),
        (("must", "Plugin support"), "met", "Extensible", False),  # one word
        (("job", "uptime monitor"), "met", "a tool", False),  # short, does not name the condition
    ],
)
def test_negation_applies_to_the_word_it_belongs_to(k, state, quote, is_evidence):
    tokens = evidence.text("", f"Intro text here. {quote}. And more.")
    condition = {"kind": k[0], "text": k[1], "origin": "stated"}
    assert evidence.directed(condition, {"s": state, "q": quote}, tokens, "o/x") is is_evidence


def test_job_is_proven_by_one_topic_not_by_words_spread_over_topics():
    hugo = ["go", "static-site-generator"]
    assert topic_proof.topic_is_job("static site generation", hugo)
    assert not topic_proof.topic_is_job("static site generation", ["static", "site", "generator"])
    assert not topic_proof.topic_is_job("monitoring", ["monitoring"])  # one word is too general


def test_job_is_proven_when_its_words_are_in_the_text_even_if_the_quote_was_copied_badly():
    """umami (real run): the judge said "met" but did not copy the quote word for word."""
    condition = [
        {"kind": "job", "text": "self-hosted web analytics", "origin": "stated"},
        {"kind": "must", "text": "self-hosted web analytics", "origin": "stated"},
    ]
    readme = "Self-hosted on your server, or in the cloud."
    candidate = _candidate("Web and product analytics platform.", readme)
    check = [{"c": c, "s": "met", "q": "self-hosted or in the cloud"} for c in (1, 2)]
    assert judging.proven(candidate, condition, check) == {1: "met", 2: "unknown"}  # job only
    # nothing is proven if the judge did not say so
    assert judging.proven(candidate, condition, []) == {1: "unknown", 2: "unknown"}
    absent = candidate | {"judge_readme": "It is not self-hosted."}
    assert judging.proven(absent, condition, check)[1] == "unknown"


def test_negation_does_not_cross_a_comma_before_the_quote():
    d = evidence.text("", "No cookies, self-hosted or in the cloud. No Docker required.")
    assert evidence.is_valid("self-hosted or in the cloud", d)
    assert not evidence.is_valid("Docker required", d, conditional=True)


def test_free_two_words_after_a_word_of_the_job_does_not_deny_it():
    spec = spec_rules.merge({"job": "edit markdown"}, None)
    condition = [judging.job_condition(spec, "x", job_assumed=False)]
    made = _candidate("Edit markdown app free for everyone")
    checks = [{"c": 1, "s": "met", "q": "edit markdown for everyone"}]  # not word for word
    assert judging.proven(made, condition, checks)[1] == "met"


@pytest.mark.parametrize("quote", ["a markdown linter …", "A markdown linter … for documentation"])
def test_an_ellipsis_at_the_end_or_between_adjacent_words_keeps_the_quote_valid(quote):
    assert evidence.is_valid(quote, evidence.tokens("A markdown linter for documentation files."))


def test_a_chinese_quote_mentions_a_condition_only_if_it_holds_its_words():
    assert evidence.mention("支持中文搜索", "它支持中文搜索功能", helps=False) is not None
    assert evidence.mention("支持中文搜索", "完全离线运行的工具", helps=False) is None


def test_a_word_of_eight_letters_ending_in_less_denies_its_stem():
    found = evidence.mention("requires code", "a codeless editor", helps=False)
    assert found is not None and not found[0]


@pytest.mark.parametrize(
    ("kind", "text", "quote", "proven"),
    [
        ("must", "works offline", "No account, API key or internet access", True),
        ("must", "works offline", "does not have access to the Internet", True),
        ("must", "works offline", "downloads covers from the internet", False),
        ("must", "works offline", "no telemetry is ever sent", False),
        ("must_not", "requires internet access", "works fully offline", True),
        ("must_not", "requires internet access", "does not work offline", False),
    ],
)
def test_offline_and_without_internet_say_the_same(kind, text, quote, proven):
    condition, check = {"kind": kind, "text": text}, {"s": "met", "q": quote}
    haystack = evidence.text(f"The tool {quote}. It finds songs.")
    assert evidence.directed(condition, check, haystack, "tool") is proven


@pytest.mark.parametrize("wish", ["supports", "works on", "runs on", "compatible with"])
def test_no_longer_supported_breaks_every_wording_of_works_on(wish):
    quote = "Python 3.9 and 3.10 are no longer supported"
    condition = {"kind": "must", "text": f"{wish} Python 3.10"}
    check = {"s": "violated", "q": quote}
    assert evidence.directed(condition, check, evidence.text(f"A tool. {quote}."), "a")
    other = {"s": "violated", "q": "Windows is no longer supported"}
    seen = evidence.text("A tool. Windows is no longer supported.")
    assert wish == "supports" or not evidence.directed(condition, other, seen, "a")


@pytest.mark.parametrize(
    ("wish", "quote", "proven"),
    [
        ("no dependencies", "Zero external dependencies", True),
        ("has no runtime dependencies", "Zero dependencies", True),
        ("no dependencies", "It is dependency-free", True),
        ("no dependencies", "No dependencies except lodash", False),
        ("no dependencies", "Few dependencies are needed", False),
    ],
)
def test_the_wordings_of_no_dependencies(wish, quote, proven):
    condition, check = {"kind": "must", "text": wish}, {"s": "met", "q": quote}
    assert evidence.directed(condition, check, evidence.text(f"A tool. {quote}."), "a") is proven


def test_not_exactly_the_same_denies_nothing():
    """qarmin/czkawka, 36,000 stars, stood 14th: the proof of the judge was refused twice."""
    said = "Similar Images - Finds images which are not exactly the same (different resolution)."
    job = [{"kind": "job", "text": "near-duplicate photo detection", "origin": "stated"}]
    row = {"name": "o/x", "description": "", "judge_readme": said}
    quote = "Finds images which are not exactly the same"
    assert judging.proven(row, job, [{"c": 1, "s": "met", "q": quote}])[1] == "met"
    refused = row | {"judge_readme": "It does not find images which are the same."}
    check = {"c": 1, "s": "met", "q": "does not find images which are the same"}
    assert judging.proven(refused, job, [check])[1] == "unknown"
