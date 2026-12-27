"""Need spec (pure): the caller's spec is "stated", the caller wins a merge, conditions are not
cut, a sentence without a spec gives no condition, the assumptions line holds only what the model
assumed."""

from builtalready.core.need import spec_rules

MODEL = {
    "job": "Lint markdown files.",
    "form": {"value": "cli", "origin": "assumed"},
    "language": {"value": "", "origin": "assumed"},
    "platform": {"value": "Linux", "origin": "stated"},
    "must": [
        {"text": "lint markdown", "origin": "stated"},
        {"text": "fix automatically", "origin": "assumed"},
    ],
    "must_not": [{"text": "Node.js", "origin": "stated"}],
    "anchors": ["DavidAnson/markdownlint"],
    "queries": ["markdown linter"],
    "names": ["igorshubovych/markdownlint-cli"],
}


def test_input_conditions_are_all_stated_and_missing_fields_empty():
    g = spec_rules.from_input(
        {"job": "x", "must": ["a", {"text": "b", "origin": "assumed"}], "form": "library"}
    )
    assert g["must"] == [{"text": "a", "origin": "stated"}, {"text": "b", "origin": "stated"}]
    assert g["form"] == {"value": "library", "origin": "stated"} and g["must_not"] == []
    assert g["language"] == {"value": "", "origin": "assumed"} and not spec_rules.is_given(
        g, "language"
    )


def test_merge_lets_the_caller_win_lists_caller_first_and_drops_repeats():
    g = spec_rules.from_input(
        {"job": "Check docs.", "must_not": ["node.js", "Docker"], "form": "action"}
    )
    b = spec_rules.merge(MODEL, g)
    assert b["job"] == "Check docs." and b["form"] == {"value": "action", "origin": "stated"}
    assert [k["text"] for k in b["must_not"]] == [
        "node.js",
        "Docker",
    ]  # the repeated Node.js is dropped
    assert b["platform"] == MODEL["platform"] and b["queries"] == MODEL["queries"]
    assert spec_rules.merge(None, g)["must_not"] == g["must_not"]
    old = spec_rules.merge(
        {"queries": ["q"], "names": ["n"]}, None
    )  # a suggestion in the old schema
    assert old["queries"] == ["q"] and old["must"] == [] and spec_rules.conditions(old) == []


def test_conditions_keep_origin_form_language_platform_and_are_not_cut():
    k = spec_rules.conditions(MODEL)
    assert [(x["kind"], x["origin"]) for x in k] == [
        ("must", "stated"),
        ("must", "assumed"),
        ("must", "assumed"),
        ("must", "stated"),
        ("must_not", "stated"),
    ]
    assert k[2]["text"] == spec_rules.FORM_TEXT["cli"] and k[3]["text"] == "runs on Linux"
    many = dict(MODEL, must_not=[{"text": f"x{i}", "origin": "stated"} for i in range(6)])
    assert sum(x["kind"] == "must_not" for x in spec_rules.conditions(many)) == 6  # not cut to 3
    malformed = dict(MODEL, form={"value": "any", "origin": "stated"})
    assert spec_rules.FORM_TEXT["cli"] not in str(spec_rules.conditions(malformed))


def test_assumptions_line_has_only_what_the_model_assumed_on_one_line():
    v = spec_rules.assumptions(MODEL)
    assert v == [
        {"field": "job", "text": "Lint markdown files."},
        {"field": "form", "text": "cli"},
        {"field": "must", "text": "fix automatically"},
    ]
    assert spec_rules.assumptions(MODEL, job_stated=True)[0]["field"] == "form"
    assert spec_rules.assumptions_line(v).startswith("Assumed: job: Lint") and "\n" not in str(v)
    assert spec_rules.assumptions_line([]) == ""


def test_a_condition_that_comes_twice_stands_once():
    must = [{"text": "Written in Rust", "origin": "stated"}]
    spec = dict(MODEL, must=must, language={"value": "Rust", "origin": "stated"})
    rust = [one for one in spec_rules.conditions(spec) if "rust" in one["text"].lower()]
    assert len(rust) == 1 and rust[0]["field"] == "language"


def test_assumed_language_and_platform_stay_assumed_and_do_not_eliminate():
    from builtalready.core.judgment import judging

    m = dict(MODEL, language={"value": "Rust", "origin": "assumed"})
    k = spec_rules.conditions(m)
    language = next(x for x in k if x.get("field") == "language")
    platform = next(x for x in k if "Linux" in x["text"])
    assert language["origin"] == "assumed" and platform["origin"] == "stated"
    state = dict.fromkeys(range(1, len(k) + 1), "unknown") | {k.index(language) + 1: "violated"}
    assert (
        judging.label(k, state)[0] == "assumption_violated"
    )  # violating an assumed language does not eliminate


def test_assumed_any_form_is_not_in_the_assumptions():
    m = dict(MODEL, form={"value": "any", "origin": "assumed"})
    assert not any(v["field"] == "form" for v in spec_rules.assumptions(m))


def test_fit_within_keeps_the_caller_first_and_cuts_model_items_even_if_stated():
    model = dict(MODEL, must=[{"text": f"m{i}", "origin": "stated"} for i in range(3)])
    given = spec_rules.from_input({"must": ["g"]})
    a, failed = spec_rules.fit_within(spec_rules.merge(model, given), {"must": 2})
    assert [k["text"] for k in a["must"]] == ["g", "m0"] and failed == 2


def test_excluded_language_does_not_also_become_a_language_condition():
    """Real run: "a Python type checker not written in Python" became both a "written in Python"
    must and an exclusion."""
    language = {"value": "Python", "origin": "stated"}
    excluded = [{"text": "written in Python", "origin": "stated"}]
    a = spec_rules.merge({"job": "type checker", "language": language, "must_not": excluded}, None)
    assert [(k["kind"], k["text"]) for k in spec_rules.conditions(a)] == [
        ("must_not", "written in Python")
    ]
    a = spec_rules.merge(
        {"job": "type checker", "language": language | {"value": "Go"}, "must_not": excluded}, None
    )
    assert ("must", "written in Go") in [(k["kind"], k["text"]) for k in spec_rules.conditions(a)]


def test_a_must_that_explains_the_language_replaces_written_in():
    """Real run: "usable from Node.js" also became "written in Node.js" and put engines in Rust
    with Node packages behind."""
    spec = spec_rules.empty() | {"language": {"value": "Node.js", "origin": "stated"}}

    def texts(must: str) -> list[str]:
        wanted = spec | {"must": [{"text": must, "origin": "stated"}]}
        return [condition["text"] for condition in spec_rules.conditions(wanted)]

    assert texts("usable from Node.js") == ["usable from Node.js"]
    assert texts("built with Node.js") == ["built with Node.js", "written in Node.js"]
    assert texts("works offline") == ["works offline", "written in Node.js"]


def test_an_assumed_language_that_is_also_excluded_is_dropped():
    model = MODEL | {
        "language": {"value": "Python", "origin": "assumed"},
        "must_not": [{"text": "anything written in Python", "origin": "stated"}],
    }
    texts = [entry["text"] for entry in spec_rules.conditions(spec_rules.merge(model, None))]
    assert "anything written in Python" in texts and "written in Python" not in texts


def test_a_must_with_an_absence_after_the_comma_becomes_two():
    given = {"must": ["can run with SQLite, without a database server", "works on Windows"]}
    spec = spec_rules.from_input(given)
    texts = [item["text"] for item in spec_rules.split_absences(spec, 5)["must"]]
    assert texts == ["can run with SQLite", "without a database server", "works on Windows"]
    assert spec_rules.split_absences(spec, 2) == spec  # the schema allows no more


def test_works_without_a_thing_is_an_exclusion():
    spec = spec_rules.from_input({"must": ["works without Redis", "has a CLI"]})
    split = spec_rules.split_absences(spec, 5)
    assert [entry["text"] for entry in split["must"]] == ["has a CLI"]
    assert [entry["text"] for entry in split["must_not"]] == ["requires Redis"]
