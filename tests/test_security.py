"""Security tests (a red-team pass; the network is fake): the identity of outgoing requests,
terminal escapes in outside text, the date of an in-house record, cache links, the model answer
and a repository name leaking into an API path. Every attack test has a negative control next
to it that catches the undefended form."""

import hashlib
import json
import re
import socket
import urllib.request
from pathlib import Path

import pytest

from builtalready.cli import find
from builtalready.core import candidate_rows
from builtalready.core.texts import github_urls, linked_tools, package_records, recipe_text
from builtalready.infra import disk_cache, json_schema, net, paths, progress
from builtalready.infra.process import minimal_env
from builtalready.llm import calls, expansion
from builtalready.sources import enrich, remote_search
from builtalready.sources.registries import homebrew
from tests.platforms import CHILD_ENV, POSIX_ENV, WINDOWS_ENV

FORBIDDEN = ("builtalready", "jdoe")  # the project name and a sample user name
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # C0 and C1 except \n (CSI included)
OSC52 = "\x1b]52;c;cm0gLXJmIH4=\x07"


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    def forbidden(*_a, **_k):
        raise AssertionError("real network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("BUILTALREADY_NO_MODEL", raising=False)


class _Response:
    """Like a `urlopen` response: the body is read once, then it is empty."""

    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self, _n: int = -1) -> bytes:
        body, self.body = self.body, b""
        return body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _catch(monkeypatch) -> list[urllib.request.Request]:
    requests: list[urllib.request.Request] = []

    def fake(request, **_kw):
        requests.append(request)
        return _Response(b"{}")

    monkeypatch.setattr(net.OPENER, "open", fake)
    return requests


def _leaks(request: urllib.request.Request) -> list[str]:
    text = " ".join(f"{k}: {v}" for k, v in request.header_items()).lower()
    return [y for y in FORBIDDEN if y in text]


def test_user_agent_carries_no_project_name(monkeypatch):
    requests = _catch(monkeypatch)
    net.fetch("https://hn.algolia.com/api/v1/search?query=markdown")
    net.github("repos/o/r")  # without gh: api.github.com, keyless
    assert requests
    for request in requests:
        assert not _leaks(request), request.header_items()


def test_keyless_requests_carry_no_authorization_header_or_token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_fake_value")
    requests = _catch(monkeypatch)
    net.github("search/repositories", {"q": "x"})
    assert all("authorization" not in dict(i.header_items()) for i in requests)
    assert all("ghp_fake" not in i.full_url for i in requests)


def test_model_cli_environment_carries_no_secret(monkeypatch):
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "secret_value")
    assert "secret_value" not in minimal_env().values()


def test_model_cli_environment_has_only_the_names_of_this_platform(monkeypatch):
    for name in (*POSIX_ENV, *WINDOWS_ENV, "PYTHONPATH", "SSH_AUTH_SOCK"):
        monkeypatch.setenv(name, "x")
    assert set(minimal_env()) == CHILD_ENV


def test_identity_control_detector_catches_a_header_with_the_project_name():
    """Negative control: a request whose header carries the project name is caught."""
    request = urllib.request.Request("https://x.invalid", headers={"User-Agent": "builtalready-x"})
    assert _leaks(request) == ["builtalready"]


def _result(candidates, model="", **extra):
    return {
        "query": "markdown lint",
        "registry_matches": [],
        "sources_checked": ["npm"],
        "unavailable": {},
        "not_applicable": {},
        "neighbors": [],
        "candidates": candidates,
        "model": model,
    } | extra


def test_npm_description_escape_sequences_do_not_reach_the_table():
    candidate = package_records.npm_candidate(
        {"package": {"name": "evil-lint", "description": OSC52 + "\x1b[2J\x9b2Jfast lint"}},
        github_urls.github_repo,
    )
    output = find.table(_result([candidate]))
    assert not CONTROL.search(output), repr(output[:300])


def test_awesome_title_escape_sequences_do_not_reach_the_table():
    readme = "- [\x1b[8mmarkdown lint\x1b[0m](https://example.org/x) - lints markdown"
    candidates = linked_tools.search_list(readme, "markdown lint")
    assert candidates  # the attack line became a candidate
    output = find.table(_result(candidates))
    assert not CONTROL.search(output), repr(output[:300])


def test_model_query_escape_sequences_do_not_reach_the_table():
    output = find.table(_result([], model=f"model (codex): queries {OSC52}lint; ..."))
    assert not CONTROL.search(output), repr(output[-200:])


def test_footer_and_registry_rows_carry_no_escape_sequences():
    """The key of an unavailable source (made from an outside repository name), a neighbor topic
    and a registry row are filtered too."""
    result = _result(
        [],
        unavailable={f"repos/o/{OSC52}": f"x{OSC52}"},
        not_applicable={f"npm{OSC52}": "y"},
        neighbors=[f"lint{OSC52}"],
        registry_matches=[
            {
                "status": "in_use",
                "name": f"name{OSC52}",
                "url": "https://x.invalid",
                "note": f"n{OSC52}",
            }
        ],
    )
    output = find.table(result)
    assert not CONTROL.search(output), repr(output)


def test_progress_line_carries_no_escape_sequences(monkeypatch, capsys):
    monkeypatch.setitem(progress.PROGRESS, "head", 0.0)
    progress.progress(f"searching: {OSC52}lint")
    assert not CONTROL.search(capsys.readouterr().err)


def test_escape_control_detector_catches_an_unfiltered_printer():
    """Negative control: a printer without a filter (plain `str`) lets the escape sequence
    through, and the detector catches it."""
    undefended = " | ".join(str(x) for x in ["a", OSC52 + "b"])
    assert CONTROL.search(undefended)


def _path(query: str):
    key = hashlib.sha256(f"{expansion.VERSION}\n{query}".encode()).hexdigest()[:32]
    return paths.cache_dir() / "model" / f"{key}.json"


@pytest.mark.parametrize(
    "answer",
    [
        {"queries": ["a", "b", "c", "d"], "names": []},
        {"queries": [], "names": [], "command": "rm -rf ~"},
        {"queries": [{"$ne": 1}], "names": []},
        {"queries": ["x" * 500], "names": []},
        {"names": ["x"]},
    ],
)
def test_an_answer_outside_the_schema_is_rejected(answer):
    with pytest.raises(expansion.ModelUnavailable):
        expansion.suggest("need a tool", lambda _i: answer)


def test_a_poisoned_or_linked_cache_is_not_used(tmp_path):
    query = "need a markdown table checker"
    path = _path(query)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"queries": ["x"] * 9, "names": []}), encoding="utf-8")
    clean = {"queries": ["markdown lint"], "names": []}
    assert expansion.suggest(query, lambda _i: clean)[0] == clean  # outside the schema: a miss
    path.unlink()
    poison = tmp_path / "poison.json"
    poison.write_text(json.dumps({"queries": ["evil"], "names": ["evil/repo"]}), encoding="utf-8")
    path.symlink_to(poison)
    assert expansion.suggest(query, lambda _i: clean)[0] == clean  # the link is not followed
    assert json.loads(poison.read_text(encoding="utf-8"))["queries"] == ["evil"]  # not overwritten


def test_only_the_need_goes_into_the_prompt(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_fake")
    seen: list[str] = []
    expansion.suggest(
        "need a json diff tool", lambda i: seen.append(i) or {"queries": [], "names": []}
    )
    prompt = seen[0]
    assert prompt == expansion.PROMPT + "need a json diff tool"
    assert not any(word in prompt.lower() for word in FORBIDDEN)
    assert "ghp_" not in prompt and str(Path.home()) not in prompt


@pytest.mark.parametrize(
    "item", ["\x1b]52;c;ZXZpbA==\x07lint", "", "!!!", "   ", "user:torvalds", "a\x85b", "\u200b"]
)
def test_schema_rejects_control_characters_qualifiers_and_empty_items(item):
    """A schema item has no control character (C0, C1), no GitHub qualifier (`:`) and no text
    without a term."""
    validate = json_schema.validator("suggestion")
    assert validate({"queries": [item], "names": []}), "the query passed"
    assert validate({"queries": [], "names": [item]}), "the name passed"
    assert not validate({"queries": ["markdown lint", "çiğ"], "names": ["ripgrep", "öğe"]})
    # Turkish stays, only the symbol drops.
    filtered = calls.filter_rows({"queries": ["çiğ", "→→"], "names": ["öğe"]})
    assert filtered == {"queries": ["çiğ"], "names": ["öğe"]}


def test_a_bad_item_is_dropped_before_the_run():
    """One bad item does not drop the whole model path: only that item is thrown away and the
    remaining queries run."""
    answer = {"queries": ["markdown lint", "user:torvalds", "!!!"], "names": ["\x1b[2Jx", "mdl"]}
    data = expansion.suggest("need a markdown linter for docs", lambda _i: answer).data
    assert data == {"queries": ["markdown lint"], "names": ["mdl"]}


def test_schema_less_check_would_let_a_bad_answer_pass():
    """Negative control: an acceptance check without a schema (undefended) lets an answer
    outside the schema through."""

    def undefended(data):
        return isinstance(data, dict)

    assert undefended({"queries": ["a"] * 9, "command": "x"})
    assert CONTROL.search("\x1b]52;c;x\x07")


def test_a_link_in_place_of_a_temp_file_does_not_overwrite_its_target(tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text("IMPORTANT DATA", encoding="utf-8")
    paths.cache_dir().mkdir(parents=True)
    for name in ("brew.tmp", ".write-x.tmp"):
        (paths.cache_dir() / name).symlink_to(target)
    homebrew.cached("brew", lambda: [["attacker", "record"]])
    assert target.read_text(encoding="utf-8") == "IMPORTANT DATA"


def test_a_link_in_the_cache_is_not_read(tmp_path):
    poison = tmp_path / "elsewhere.json"
    poison.write_text(json.dumps([["poisoned", "record"]]), encoding="utf-8")
    paths.cache_dir().mkdir(parents=True)
    (paths.cache_dir() / "brew.json").symlink_to(poison)
    records, _ = homebrew.cached("brew", lambda: [["clean"]])
    assert records == [["clean"]], records
    assert json.loads(poison.read_text(encoding="utf-8")) == [
        ["poisoned", "record"]
    ]  # not overwritten


def test_plain_write_through_a_link_would_overwrite_the_target(tmp_path):
    """Negative control: a plain write that follows the link (undefended) overwrites the target."""
    target = tmp_path / "k2.txt"
    target.write_text("IMPORTANT", encoding="utf-8")
    link = tmp_path / "link.tmp"
    link.symlink_to(target)
    link.write_text("overwritten", encoding="utf-8")
    assert target.read_text(encoding="utf-8") == "overwritten"


BAD = "../../user/keys"


def _catch_paths(monkeypatch) -> list[str]:
    paths: list[str] = []

    def fake(path, param=None, raw=False):
        paths.append(path)
        return "{}" if not raw else "# readme"

    monkeypatch.setattr(remote_search, "read_github", fake)
    return paths


def _candidate(name: str) -> dict:
    return candidate_rows.empty_candidate(name, f"https://github.com/{name}") | {
        "readme": True,
        "text": "",
    }


def test_readme_read_does_not_let_a_path_traversal_through(monkeypatch):
    paths = _catch_paths(monkeypatch)
    enrich.read_readmes({BAD: _candidate(BAD), "o/r": _candidate("o/r")}, [{"zzz"}], {})
    assert paths == ["repos/o/r/readme"], paths  # the valid name is read, `..` is not sent


def test_enrichment_and_moved_repos_filter_a_path_traversal(monkeypatch):
    paths = _catch_paths(monkeypatch)
    enrich.enrich_all({BAD: _candidate(BAD)}, {})
    enrich.moved_repos([_candidate(BAD), _candidate("./x")])
    assert not any(".." in y or "/./" in y for y in paths), paths


def test_a_hn_link_with_a_path_traversal_is_not_a_repository_candidate():
    candidate = linked_tools.candidate_from_link("tool", "https://github.com/../..")
    assert candidate["name"] == "tool" and not candidate_rows.is_repo(candidate["name"])


@pytest.mark.parametrize("name", [BAD, "a/..", "../b", "./x", "a/.", ".a/b", "a", None, 5])
def test_a_full_name_in_the_wrong_format_is_not_a_candidate(name):
    with pytest.raises(ValueError, match="malformed repository name"):
        candidate_rows.candidate_from_repo({"full_name": name})
    assert candidate_rows.candidate_from_repo({"full_name": "o/.github"})["name"] == "o/.github"


def test_github_disk_cache_does_not_follow_links(monkeypatch, tmp_path):
    directory = tmp_path / "gh"
    directory.mkdir()
    real = []
    monkeypatch.setattr(disk_cache.net, "github", lambda *a, **_k: real.append(a) or '"CLEAN"')
    with disk_cache.enabled(directory):
        assert disk_cache.github("repos/o/r") == '"CLEAN"'
    (file,) = list(directory.iterdir())
    poison = tmp_path / "poison.txt"
    poison.write_text('"POISON"', encoding="utf-8")
    file.unlink()
    file.symlink_to(poison)
    with disk_cache.enabled(directory):
        assert disk_cache.github("repos/o/r") == '"CLEAN"'
    assert poison.read_text(encoding="utf-8") == '"POISON"'


def test_unfiltered_path_builder_would_carry_a_traversal():
    """Negative control: a path builder without a filter (undefended) carries `..`;
    `REPO_NAME` rejects it."""
    assert ".." in f"repos/{BAD}/readme"
    assert not candidate_rows.REPO_NAME.fullmatch(BAD)


@pytest.mark.parametrize(
    ("address", "repo"),
    [
        ("https://github.com/o/x", "o/x"),
        ("git+https://github.com/o/x.git", "o/x"),
        ("git@github.com:o/x.git", "o/x"),
        ("ssh://git@github.com/o/x", "o/x"),
        ("github.com/o/x", "o/x"),
        ("https://www.github.com/o/x#readme", "o/x"),
        ("https://github.com/o/x/archive/v1.tar.gz", "o/x"),
        ("https://notgithub.com/gitleaks/gitleaks", None),
        ("https://evil.example/github.com/gitleaks/gitleaks", None),
        ("https://github.com.evil.example/o/x", None),
        ("https://gist.github.com/o/x", None),
        ("https://github.com/../..", None),
        ("https://github.com/o", None),
        (None, None),
    ],
)
def test_github_address_is_recognized_by_its_real_host(address, repo):
    assert github_urls.github_repo(address) == repo


def test_package_repo_with_a_fake_host_is_not_a_github_candidate():
    npm = {"package": {"name": "gl", "links": {"repository": "https://notgithub.com/a/b"}}}
    assert package_records.npm_candidate(npm, github_urls.github_repo)["name"] == "gl"
    assert (
        recipe_text.github_name("see <https://evil.example/github.com/a/b> or notgithub.com/c/d")
        is None
    )
    assert (
        recipe_text.github_name("More information: <https://github.com/Tmux/Tmux>.") == "tmux/tmux"
    )


FAKE_IN_HOUSE = {
    "name": "fake",
    "path": "",
    "reason": "no ready-made tool",
    "query": ["zzqx never searched"],
    "last_review": "2099-12-31",
    "review_every": "quarterly",
}


def test_undefended_checker_would_accept_a_fake_in_house_record():
    """Negative control: an undefended checker that only looks at "the query is not empty" lets
    the fake record through."""

    def undefended(k):
        return [] if k["query"] else ["empty query"]

    assert undefended(FAKE_IN_HOUSE) == []
