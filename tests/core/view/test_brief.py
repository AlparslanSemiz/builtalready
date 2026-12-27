"""Where to start: one tool, its command, why, and what to check."""

from datetime import date

import pytest

from builtalready.core.install import ownership
from builtalready.core.judgment import license_notes
from builtalready.core.view import brief, compared, json_view, render, tool_view
from tests import factories

TODAY = date(2026, 12, 27)


@pytest.fixture(autouse=True)
def _where_homebrew_runs(monkeypatch):
    monkeypatch.setattr(brief, "ON_WINDOWS", False)


def _row(name="o/a", stars=900, **fields):
    package = {"manager": "npm", "name": "a", "confirmed_by": "manifest", "signed": True}
    return factories.candidate(
        name, **({"match": "yes", "packages": [package], "stars": stars} | fields)
    )


def _result(*rows, **fields):
    return factories.result(*rows, **fields)


def test_a_quick_search_starts_with_the_first_tool_that_does_the_job():
    data = _result(_row(quality_notes="unclear license"), _row("o/b"), _row("o/c", match="part"))
    start = brief.start(data)
    assert start is not None
    assert (start["name"], start.get("install")) == ("o/a", "npm install a")
    assert start["check"] == ["unclear license"] and start["otherwise"] == ["o/b"]
    assert json_view.build(data)["start_here"]["name"] == "o/a"


def test_nothing_to_start_with_if_none_does_the_job():
    assert brief.start(_result(_row(match="part"))) is None
    assert brief.start(_result(_row(archived=True))) is None
    assert brief.lines(_result(factories.candidate("o/a"))) == []


@pytest.mark.parametrize(
    ("package", "expected"),
    [
        ({"confirmed_by": None}, ("", brief.NO_PACKAGE)),
        ({"one_of_several": True}, ("", brief.SEVERAL)),
        ({"outdated": "2019-01-01"}, ("", brief.LEFT_BEHIND)),
        ({"manager": "cargo"}, ("", brief.IN_WORDS["cargo"].format("a"))),
        ({"name": "a; rm -rf x"}, ("", "")),
        ({"name": "--index-url=x"}, ("", "")),
        ({"manager": "brew --cask"}, ("brew install --cask a", brief.BREW)),
    ],
)
def test_a_command_only_for_a_proven_package_with_a_plain_name(package, expected):
    whole = {"manager": "npm", "name": "a", "confirmed_by": "manifest", "signed": True} | package
    assert brief.install(_row(packages=[whole])) == expected


def test_a_well_known_tool_that_the_need_names_may_do_it_itself():
    known = factories.candidate("vercel/next.js", stars=130_000, match="part")
    data = _result(_row(), known, query="sitemap for my Next.js site")
    assert "vercel/next.js" in brief.named_in_need(data)
    assert not brief.named_in_need(_result(_row(), known, query="sitemap for my site"))
    picker = factories.candidate("react-component/picker", stars=9_000, match="yes")
    assert not brief.named_in_need(_result(_row(), picker, query="date range picker for React"))


def test_one_checked_tool_shows_each_condition_with_its_quote():
    row = _row(
        evidence=[
            {
                "condition": "not: requires Redis",
                "kind": "must_not",
                "state": "met",
                "quote": "a built-in memory store",
                "source": "readme",
            }
        ]
    )
    details = {
        "candidate": "o/a",
        "proven": ["not: requires Redis"],
        "violated": ["works offline"],
        "unknown": ["is fast"],
        "exclusions_unknown": [],
    }
    text = tool_view.view(_result(row, judge={"verdict": "verify", "details": details}), TODAY)
    assert "In short: activity unknown, not widely known" in text
    assert '- ok, not the case: requires Redis: "a built-in memory store" (readme)' in text
    assert "- BROKEN: works offline" in text and "- not mentioned: is fast" in text
    assert "install:   npm install a" in text and text.endswith(tool_view.ONE_ONLY)


def test_the_use_of_another_package_is_no_reason():
    row = _row(package=("@int/number", "1"), monthly_downloads=135_000_000, dependents=9)
    assert brief.use(row) == ""
    row = _row(package=("a", "1"), monthly_downloads=1200, dependents=3)
    assert brief.use(row).startswith("1,200 downloads/month")


@pytest.mark.parametrize(
    ("package", "downloads", "expected", "said"),
    [
        (
            {"signed": False, "much_used": True, "first_published": "2020-01-01"},
            50_000,
            "npm install a",
            "",
        ),
        ({"signed": False, "much_used": True}, 50_000, "", brief.AGELESS),
        ({"signed": False, "much_used": False}, 50_000, "", brief.LITTLE_USED),
        ({"signed": False}, 50_000, "", brief.LITTLE_USED),  # the count may be of another package
        ({"signed": True}, 0, "npm install a", ""),
    ],
)
def test_an_unsigned_package_needs_age_and_use_for_a_command(package, downloads, expected, said):
    whole = {"manager": "npm", "name": "a", "confirmed_by": "manifest"} | package
    command, doubt = brief.install(_row(packages=[whole], monthly_downloads=downloads))
    young = "unsigned package a (npm) was first published 3 days ago"
    row = _row(packages=[whole], monthly_downloads=downloads, quality_notes=young)
    assert bool(brief.install(row)[0]) is bool(whole["signed"])
    assert command == expected and doubt == ("" if expected else said)


def test_the_package_of_another_registry_does_not_stand_in_for_the_first():
    """go-feature-flag: a service in Go; its Python package is a client."""
    first = {"manager": "go", "name": "github.com/o/a", "confirmed_by": "manifest", "signed": True}
    client = {"manager": "pypi", "name": "a-client", "confirmed_by": "readme", "signed": True}
    command, said = brief.install(_row(packages=[first, client]))
    assert command == "" and "go get github.com/o/a" in said


def test_a_tool_with_a_warning_is_no_alternative():
    warned = _row("o/b", quality_notes="not an open-source license")
    start = brief.start(_result(_row(), warned, _row("o/c")))
    assert start is not None and start["otherwise"] == ["o/c"]


def test_a_formula_gives_way_to_the_same_package_in_the_languages_registry():
    formula = {"manager": "brew", "name": "typescript", "confirmed_by": "homebrew"}
    npm = {"manager": "npm", "name": "typescript", "confirmed_by": "manifest", "signed": True}
    side = {"manager": "brew", "name": "libtensorflow", "confirmed_by": "homebrew"}
    open_one = {"manager": "pypi", "name": "tensorflow", "confirmed_by": None}
    assert brief.install(_row(packages=[formula, npm]))[0] == "npm install typescript"
    assert brief.install(_row(packages=[formula]))[0] == "brew install typescript"
    assert brief.install(_row(packages=[open_one, side])) == ("", brief.NO_PACKAGE)


def test_a_server_names_its_image_and_a_doubt_of_the_judge_takes_the_command_away():
    module = {"manager": "go", "name": "github.com/o/a", "confirmed_by": None}
    image = {"name": "ghcr.io/o/a", "tag": "1.2", "confirmed_by": "owner"}
    server = brief.start({"candidates": [_row(packages=[module], images=[image])]})
    assert server and "its own container image: ghcr.io/o/a:1.2" in server["why"]
    assert not server["check"]
    signed = {"manager": "npm", "name": "a", "confirmed_by": "manifest", "signed": True}
    row = _row(packages=[signed], disputed=[1], judge="fit: says 3.10 is gone")
    doubted = brief.start({"candidates": [row]})
    assert doubted and "install" not in doubted
    assert doubted["check"] == ["the judge doubts a condition: fit: says 3.10 is gone"]
    broken = {
        "condition": "offline",
        "kind": "must",
        "state": "violated",
        "quote": "",
        "source": "",
    }
    assert brief.install(_row(packages=[signed], evidence=[broken])) == (
        "",
        "it breaks a condition",
    )


def test_a_demo_without_a_license_gives_way_and_little_use_is_named():
    demo = _row("o/demo", license="none")
    thin = _row("o/a-thin", stars=30, license="MIT", monthly_downloads=300_000)
    base = _row("o/base", license="MIT", monthly_downloads=400_000_000)
    found = brief.start({"candidates": [demo, thin, base]})
    assert found and found["name"] == "o/a-thin"
    assert found["check"] == [
        "far less used than o/base (400,000,000 downloads/month): does it do more than that one?"
    ]
    alone = {"candidates": [demo]}
    assert brief.start(alone) is None
    assert render.no_whole_line(alone).endswith("nobody may reuse them: o/demo.")
    tiny = {"candidates": [demo, _row("o/tiny", stars=0, license="MIT")]}
    assert brief.start(tiny) is None
    assert "o/demo has no license" in (line := render.no_whole_line(tiny)) and "o/tiny" in line


def test_a_formula_says_where_it_runs_and_names_the_module():
    formula = {"manager": "brew", "name": "goose", "confirmed_by": "homebrew"}
    module = {"manager": "go", "name": "github.com/pressly/goose/v3", "confirmed_by": "manifest"}
    command, said = brief.install(_row(packages=[formula, module]))
    assert command == "brew install goose"
    assert said.startswith(brief.BREW) and "go get github.com/pressly/goose/v3" in said


def test_one_checked_tool_has_a_summary_too():
    signed = {"manager": "npm", "name": "a", "confirmed_by": "manifest", "signed": True}
    row = _row(packages=[signed])
    del row["match"]
    found = brief.start({"candidates": [row], "only_one": True})
    assert found and found.get("install") == "npm install a"


def test_no_sentence_with_a_command_for_a_crate_that_is_not_safe():
    formula = {"manager": "brew", "name": "widget", "confirmed_by": "homebrew"}
    crate = {"manager": "cargo", "name": "widget", "confirmed_by": "manifest", "signed": False}
    assert brief.install(_row("o/widget", packages=[formula, crate]))[1] == brief.BREW
    used = crate | {"much_used": True, "first_published": "2020-01-01"}
    assert "cargo add widget" in brief.install(_row(packages=[formula, used]))[1]


def test_a_go_module_needs_no_count():
    module = {"manager": "go", "name": "github.com/o/a", "confirmed_by": "manifest"}
    assert "go get github.com/o/a" in brief.install(_row(packages=[module]))[1]


@pytest.mark.parametrize(
    ("fact", "said"),
    [
        ("in_maintenance", "in maintenance mode (fixes only, says the project)"),
        ("given_up", "given up by"),
    ],
)
def test_a_project_that_says_it_has_stopped_is_not_called_active(fact, said):
    row = _row(last_push="2026-12-20", **{fact: True})
    assert f"In short: {said}" in tool_view.view(_result(row), TODAY)


def test_on_windows_no_command_of_homebrew(monkeypatch):
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    formula = {"manager": "brew", "name": "lychee", "confirmed_by": "homebrew"}
    crate = {"manager": "cargo", "name": "lychee", "confirmed_by": "manifest", "signed": True}
    wheel = {"manager": "pypi", "name": "lychee-bin", "confirmed_by": "manifest", "signed": True}
    assert brief.install(_row("o/lychee", packages=[formula, wheel])) == (
        "pip install lychee-bin",
        "",
    )
    assert "cargo install lychee" in brief.install(_row(packages=[formula, crate]))[1]
    assert brief.install(_row(packages=[formula])) == ("", brief.NO_BREW)


def test_a_formula_with_another_name_may_be_a_part():
    formula = {"manager": "brew", "name": "mmctl", "confirmed_by": "homebrew"}
    said = brief.install(_row("mattermost/mattermost", packages=[formula]))[1]
    assert "this installs `mmctl`" in said
    formula = formula | {"name": "mattermost"}
    assert brief.install(_row("mattermost/mattermost", packages=[formula]))[1] == brief.BREW


def test_a_young_successor_and_a_hardly_known_alternative():
    new = {"manager": "npm", "name": "@o/new", "confirmed_by": "manifest", "signed": True}
    old = {"manager": "npm", "name": "@o/old", "confirmed_by": "manifest", "outdated": "2024-01-01"}
    row = _row(packages=[new, old], package=("@o/new", "0.5.4"))
    found = brief.start(_result(row, _row("o/tiny", stars=23), _row("o/known", stars=900)))
    assert found and found["otherwise"] == ["o/known"]
    assert any("0.5.4 is an early one; it replaces @o/old" in line for line in found["check"])
    row["package"] = ("@o/new", "7.0.0")
    later = brief.start(_result(row))
    assert later and not any("young" in line for line in later["check"])


def test_a_name_that_a_candidate_gives_itself_is_not_missing():
    row = _row("usefathom/fathom", description="Fathom Lite. Simple website analytics")
    result = {"candidates": [row], "unresolved_names": ["Fathom Lite", "Plausible"]}
    assert render.unresolved(result) == ["Plausible"]


def test_a_program_without_a_safe_command_on_windows_names_its_packages(monkeypatch):
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    formula = {"manager": "brew", "name": "lychee", "confirmed_by": "homebrew"}
    wheel = {"manager": "pypi", "name": "lychee-bin", "confirmed_by": "manifest", "signed": False}
    command, doubt = brief.install(_row("lycheeverse/lychee", packages=[formula, wheel]))
    assert not command and "it also names lychee-bin (pypi): unsigned" in doubt


def test_the_first_pick_carries_what_the_judge_warns_of():
    details = {"candidate": "o/a", "proven": ["job"], "unknown": [], "violated": []}
    details |= {"exclusions_unknown": [], "verify": ["few people use it yet"], "risks": ["needs X"]}
    result = {"candidates": [_row(judge="fit: yes")]}
    result["judge"] = {"verdict": "verify", "details": details}
    found = brief.start(result)
    assert found and {"few people use it yet", "needs X"} <= set(found["check"])


def test_a_service_without_downloads_is_compared_by_stars_and_dates():
    dates = {"created": "2026-06-19", "last_push": "2026-07-10"}
    young = _row("o/whook", stars=64, monthly_downloads=None, **dates)
    check = compared.doubts([young, _row("o/outpost", stars=1_110)])
    assert "far less known than o/outpost (1,110 stars)" in check[0]
    assert "within 22 days (2026-06-19 to 2026-07-10)" in check[1]
    assert not compared.doubts([_row("o/a", stars=900), _row("o/b", stars=2_000)])


def test_the_conditions_of_the_call_are_named_as_unchecked():
    entry = {"text": "Uptime Kuma", "origin": "stated"}
    result = {"query": "uptime monitor", "spec": {"must": [], "must_not": [entry]}}
    assert render.unchecked(result) == '"not: Uptime Kuma"'


def test_a_deprecated_package_gets_no_command():
    package = {"manager": "npm", "name": "request", "confirmed_by": "manifest", "signed": True}
    row = _row("request/request", packages=[package])
    assert brief.install(row) == ("npm install request", "")
    assert brief.install(row | {"package_status": "withdrawn"}) == ("", brief.WITHDRAWN)


def test_a_package_with_another_name_may_be_a_part_in_every_registry():
    """`pip install mappy` gives a library, not the aligner minimap2."""
    package = {"manager": "pypi", "name": "mappy", "confirmed_by": "manifest", "signed": True}
    row = _row("lh3/minimap2", packages=[package], package=("mappy", "2"), monthly_downloads=5)
    assert brief.install(row) == ("pip install mappy", brief.PART.format("mappy"))
    assert render.usage(row).endswith("(of mappy)")


def test_a_license_in_the_need_is_compared_and_not_called_unchecked():
    copyleft = _row("o/a-copyleft", license="AGPL-3.0")
    free = _row("o/a-free", license="MIT")
    need = "read PDF files, with progress (bar), MIT license"
    result = factories.result(copyleft, free, query=need, conditions_checked=False)
    license_notes.add(result)
    found = brief.start(result)
    assert found and found["name"] == "o/a-free"
    said = " ".join(found["check"])
    assert "progress" in said and "MIT" not in said
    result["query"] = "read PDF files, MIT license"
    assert render.unchecked_line(result) == ""


def test_json_has_no_markdown_escapes():
    result = _result(_row("o/a"), query="log, with names (PII) removed", conditions_checked=False)
    assert "(PII)" in json_view._hints(result)[0]


def test_the_doubt_about_a_package_stays_beside_an_image():
    package = {"manager": "pypi", "name": "a", "confirmed_by": "manifest", "signed": False}
    image = {"name": "ghcr.io/o/a", "tag": "", "confirmed_by": "owner"}
    row = _row(packages=[package], images=[image])
    found = brief.start(_result(row))
    assert found and brief.LITTLE_USED in found["check"]
    assert "unsigned and little used" in ownership.plain_names(row)[0]


def test_a_first_pick_without_a_command_names_one_that_has_it(monkeypatch):
    """lychee on Windows: only on Homebrew, while linkinator is on npm."""
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    brew = {"manager": "brew", "name": "lychee", "confirmed_by": "homebrew"}
    npm = {"manager": "npm", "name": "linkinator", "confirmed_by": "attestation", "signed": True}
    first = _row("o/lychee", packages=[brew], match="yes")
    second = _row("o/linkinator", packages=[npm], match="yes", stars=1300)
    found = brief.start(_result(first, second))
    assert found and "install" not in found
    assert "no command for it here; o/linkinator has one: npm install linkinator" in found["check"]


@pytest.mark.parametrize(
    ("created", "stars", "downloads", "is_shown"),
    [
        ("2026-12-26", 0, None, False),  # a hostile repository can sign too
        ("2026-12-26", 5000, None, False),  # stars can be bought within days
        ("2020-01-01", 500, None, True),  # a known project publishes a new package
        ("2026-12-26", 0, 30_000, True),
    ],
)
def test_a_new_signed_package_needs_an_established_project(created, stars, downloads, is_shown):
    package = {"manager": "pypi", "name": "a", "confirmed_by": "manifest", "signed": True}
    package["first_published"] = "2026-12-26"
    row = _row(packages=[package], stars=stars, created=created, monthly_downloads=downloads)
    row["quality_notes"] = ", ".join(ownership.young(row, date(2026, 12, 27)))
    command, doubt = brief.install(row)
    assert (command, doubt) == (("pip install a", "") if is_shown else ("", brief.NEW_AND_SIGNED))


def test_the_readmes_command_for_windows_stands_in_for_homebrew(monkeypatch):
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    brew = {"manager": "brew", "name": "lychee", "confirmed_by": "homebrew"}
    crate = {"manager": "cargo", "name": "lychee", "confirmed_by": "manifest", "signed": True}
    row = _row(
        "o/lychee", packages=[brew, crate], windows_command="winget install lycheeverse.lychee"
    )
    assert brief.install(row) == ("winget install lycheeverse.lychee", "")
    npm = {"manager": "npm", "name": "lychee", "confirmed_by": "manifest", "signed": True}
    both = _row(
        "o/lychee", packages=[brew, npm], windows_command="winget install lycheeverse.lychee"
    )
    assert brief.install(both)[0] == "npm install lychee"


def test_a_new_and_unknown_tool_is_not_the_first_advice():
    """uptimy/agent (80 stars, three months old) stood before Uptime Kuma."""
    new = _row("o/new", stars=80, created="2026-10-01", last_push="2026-12-20")
    known = _row("o/known", stars=95_000, created="2021-07-03")
    found = brief.start(_result(new, known))
    assert found and found["name"] == "o/known"
    old = _row("o/old", stars=80, created="2021-01-01")
    assert (found := brief.start(_result(old, known))) and found["name"] == "o/old"


def test_a_binding_is_not_the_program_on_windows(monkeypatch):
    monkeypatch.setattr(brief, "ON_WINDOWS", True)
    brew = {"manager": "brew", "name": "minimap2", "confirmed_by": "homebrew"}
    binding = {"manager": "pypi", "name": "mappy", "confirmed_by": "manifest", "signed": True}
    command, doubt = brief.install(_row("lh3/minimap2", packages=[brew, binding]))
    assert not command and "pip install mappy is by its name maybe only a part" in doubt


def test_a_project_that_moved_gets_no_command():
    """`npm install xlsx` is the old one: SheetJS publishes on its own site."""
    command, doubt = brief.install(_row(new_home="https://git.sheetjs.com/sheetjs/sheetjs"))
    assert not command and "moved" in doubt and "https://git.sheetjs.com/sheetjs/sheetjs" in doubt


def test_the_first_pick_says_that_it_is_an_alpha():
    found = brief.start(_result(_row(maturity="alpha")))
    assert found and "the project calls itself alpha" in found["check"]


def test_an_image_is_no_reason_for_somebody_without_docker():
    image = {"name": "ghcr.io/o/a", "confirmed_by": "owner"}
    row = _row(images=[image], packages=[], readme_exclusions={"docker": "optional"})
    wanted = brief.start(_result(row, query="uptime monitor"))
    refused = brief.start(_result(row, query="uptime monitor without Docker"))
    assert wanted and any("container image" in line for line in wanted["why"])
    assert refused and not any("container image" in line for line in refused["why"])
    assert "its README shows a way without docker" in refused["why"]


def test_the_tool_that_names_the_thing_comes_before_one_that_does_not():
    whole = _row("adobe/react-spectrum", stars=16_000, not_named=["range", "picker"])
    exact = _row("o/daterange", stars=560, description="A date range picker for your React app")
    assert (found := brief.start(_result(whole, exact))) and found["name"] == "o/daterange"
    other = _row("o/calendar", stars=560, description="A calendar")
    assert (found := brief.start(_result(whole, other))) and found["name"] == whole["name"]
    hardly_known = {**exact, "stars": 40}
    assert (found := brief.start(_result(whole, hardly_known))) and found["name"] == whole["name"]


def test_the_package_of_the_language_that_was_asked_for_comes_first():
    crate = {"manager": "cargo", "name": "a", "confirmed_by": "manifest", "signed": True}
    wheel = {"manager": "pypi", "name": "a", "confirmed_by": "readme", "signed": True}
    row = _row(packages=[crate, wheel])
    found = brief.start(_result(row, query="a library for Python that applies patches"))
    assert found is not None and found.get("install") == "pip install a"
    for need in ("a library that applies patches", "a patch tool without Python"):
        found = brief.start(_result(row, query=need))
        assert found is not None and "cargo add a" in str(found["check"])
    unproven = _row(packages=[crate, wheel | {"confirmed_by": None}])
    found = brief.start(_result(unproven, query="patches in Python"))
    assert found is not None and "install" not in found


def test_an_archived_tool_neither_starts_nor_hides_the_reason():
    old = _row("o/old", archived=True)
    found = brief.start(_result(old, _row("o/b")))
    assert found is not None and found["name"] == "o/b"
    data = _result(old, _row("o/c", match="part"))
    assert brief.start(data) is None
    assert render.no_whole_line(data).startswith("Only archived tools do the whole job: o/old.")


def test_a_lesser_known_tool_with_a_proven_and_used_package_is_an_alternative():
    zeyrek = _row("o/zeyrek", 73, monthly_downloads=15_000)
    found = brief.start(_result(_row(), zeyrek, _row("o/c", 73, monthly_downloads=100)))
    assert found is not None and found["otherwise"] == ["o/zeyrek"]


def test_few_downloads_beside_many_stars_say_what_was_counted():
    package = {"manager": "cargo", "name": "a", "confirmed_by": "manifest"}
    counted = {"package": ("a", "1"), "ecosystem": "cargo", "monthly_downloads": 163}
    assert "(of a)" in render.usage(_row(stars=36_000, packages=[package], **counted))
    assert "(of a)" not in render.usage(_row(stars=900, packages=[package], **counted))


def test_the_client_of_a_server_is_maybe_a_part():
    formula = {"manager": "brew", "name": "kubernetes-cli", "confirmed_by": "homebrew"}
    assert "maybe only a part" in brief.install(_row("k8s/kubernetes", packages=[formula]))[1]
    formula["name"] = "acme-cli"
    assert "maybe only a part" not in brief.install(_row("o/acme-cli", packages=[formula]))[1]


def test_a_deprecated_tool_gives_way_to_a_solid_one():
    old = _row("o/old", 186, package_status="deprecated")
    found = brief.start(_result(old, _row("o/odiff", 3_332)))
    assert found is not None and found["name"] == "o/odiff"
    assert "o/old is first in the list, but its package was deprecated" in found["why"]
    alone = brief.start(_result(old))
    assert alone is not None and alone["name"] == "o/old"


def test_a_package_that_only_the_project_names_is_told_apart_from_a_strangers():
    package = {"manager": "npm", "name": "filepond", "confirmed_by": None, "one_sided": True}
    command, doubt = brief.install(_row("pqina/filepond", packages=[package]))
    assert command == "" and doubt.startswith("the project uses the name filepond (npm), but")
    assert "NOT confirmed" not in ownership._proof(package)


def test_the_preferred_package_is_whole_and_the_use_of_the_own_name_counts():
    package = {"manager": "npm", "name": "@d/react", "confirmed_by": "readme", "signed": True}
    used = {"package": ("a", "1"), "ecosystem": "npm", "monthly_downloads": 230_000_000}
    row = _row(packages=[package], main_package="@d/react", **used)
    assert brief.install(row) == ("npm install @d/react", "")
    assert brief.use(row).startswith("230,000,000 downloads/month") and "(of a)" in brief.use(row)


@pytest.mark.parametrize(("use", "warns"), [({}, True), ({"dependents": 40}, False)])
def test_a_signed_package_whose_use_is_unknown_gets_a_caution(use, warns):
    package = {"manager": "npm", "name": "widget", "confirmed_by": "readme", "signed": True}
    command, doubt = brief.install(_row("o/widget", packages=[package], stars=0, **use))
    assert command == "npm install widget"
    assert (brief.SIGNED_UNUSED in doubt) is warns


def test_a_package_that_the_project_does_not_confirm_is_said():
    package = {"manager": "npm", "name": "@d/react", "confirmed_by": "attestation"}
    row = _row(packages=[package], asked_package="@d/core")
    assert brief.unnamed(row) == brief.UNNAMED.format("@d/core")
    assert brief.unnamed(row | {"asked_package": "@d/React"}) == brief.unnamed(_row()) == ""


def test_a_tool_that_hardly_anybody_uses_is_not_the_first_advice():
    known = {"stars": 2_000, "monthly_downloads": 40_000_000, "match": "yes", "license": "MIT"}
    first = _row("o/thin", stars=53, monthly_downloads=5_000, match="yes")
    found = brief.start(_result(first, _row("o/limits", **known)))
    assert found and found["name"] == "o/limits"
    assert "o/thin is first in the list, but hardly anybody uses it" in " ".join(found["why"])
    vague = _row("o/limits", not_named=["redis"], **known)
    assert (found := brief.start(_result(first, vague))) and found["name"] == "o/thin"


def test_a_license_that_was_found_later_is_no_risk():
    details = {"proven": [], "exclusions_unknown": [], "unknown": [], "verify": []}
    details |= {"candidate": "o/a", "risks": ["no license detected", "needs Redis"]}
    assert brief._by_proof(details, [], {"license": "MIT"})[1] == ["needs Redis"]
    assert len(brief._by_proof(details, [], {"license": "none"})[1]) == 2


def test_a_package_that_was_asked_for_gets_no_command_of_another_one():
    signed = {"manager": "npm", "name": "@hot/dom", "confirmed_by": "manifest", "signed": True}
    row = _row(packages=[signed])
    assert brief.install(row)[0] == "npm install @hot/dom"
    assert brief.install(row | {"asked_package": "dom"}) == ("", brief.OTHER_PACKAGE)


def test_a_go_module_that_nobody_uses_gets_no_command():
    module = {"manager": "go", "name": "github.com/o/a", "confirmed_by": "manifest"}
    assert "go get" not in brief.install(_row(packages=[module], stars=1))[1]


def test_a_hardly_known_pick_names_the_better_known_parts():
    """PDF2Excel, 43 stars, stood alone before tabula and camelot."""
    first = _row("o/small", stars=43)
    part = _row("o/tabula", stars=7507, match="part")
    start = brief.start(_result(part, first, _row("o/tiny", stars=60, match="part")))
    assert start and start["name"] == "o/small"
    assert "hardly known; far better known for a part of the job: o/tabula" in start["check"]
    alone = brief.start(_result(part, _row("o/big", stars=900)))
    assert alone and not any("hardly known" in line for line in alone["check"])


def test_words_of_the_need_that_only_the_others_say_are_named():
    start = brief.start(_result(_row(unsaid=["webp"])))
    assert start and any("do not say: webp" in line for line in start["check"])
