"""Hub index download: the budget and 429 (once stopped, no request goes out), paging, splitting
into parts (Markdown page, collection and topic in the tree, family). The builder skips a finished
part, notes one that cannot be fetched, and resumes where it stopped. The network is faked."""

import contextlib
import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from builtalready.builders import hub_builder, hub_fetch
from builtalready.infra.net import Http, Unavailable


def _no_wait(monkeypatch):
    monkeypatch.setattr(hub_fetch, "sleep", lambda _: None)


def test_the_budget_and_a_429_stop_the_run_and_no_further_request_goes_out(monkeypatch):
    _no_wait(monkeypatch)
    requests = []

    def fetch(url, *_):
        requests.append(url)
        raise Unavailable("HTTP 429", None, Http(429))

    monkeypatch.setattr(hub_fetch, "fetch", fetch)
    budget = hub_fetch.Budget(5)
    for _ in range(2):
        with pytest.raises(hub_fetch.Stopped, match="429"):
            budget.json("https://e.example/x")
    assert len(requests) == 1
    with pytest.raises(hub_fetch.Stopped, match="budget"):
        hub_fetch.Budget(0).json("https://e.example/x")


def test_an_error_that_only_contains_429_does_not_stop_the_run(monkeypatch):
    _no_wait(monkeypatch)

    def fetch(*_):
        raise Unavailable("the connection closed 14290 bytes before the end")

    monkeypatch.setattr(hub_fetch, "fetch", fetch)
    budget = hub_fetch.Budget(5)
    for _ in range(2):
        with pytest.raises(Unavailable, match="14290"):
            budget.json("https://e.example/x")
    assert budget.counter == 2 and not budget.stopped


def test_a_part_that_suddenly_has_no_rows_keeps_the_old_ones(monkeypatch, tmp_path):
    """An error page or a changed format parses to nothing; it wiped the stored rows, was marked
    done and nothing said so."""
    _no_wait(monkeypatch)
    items = [{"name": "T", "category": "C", "homepage_url": "https://t.example", "repo_url": ""}]
    answer = {"items": items}
    monkeypatch.setattr(hub_fetch, "fetch", lambda *_: json.dumps(answer))
    hub = {"name": "cncf/landscape", "form": "cncf", "url": "https://l.example/", "license": ""}
    with contextlib.closing(hub_builder.open_copy(tmp_path / "d.db")) as connection:

        def collect():
            notes = hub_builder.collect(connection, hub, hub_fetch.Budget(5), refresh=True)
            return notes, connection.execute("SELECT count(*) FROM entry").fetchone()[0]

        assert collect() == ([], 1)
        connection.execute("UPDATE done SET date = '2026-12-01'")
        answer = {"entries": items}
        assert "no list `items`" in collect()[0][0]
        answer = {"items": []}
        assert collect() == (["cncf/landscape: the answer has no entries; the old ones stay"], 1)
        assert connection.execute("SELECT date FROM done").fetchone() == ("2026-12-01",)


def test_a_list_comes_from_its_readme_and_the_selection_from_ecosystems(monkeypatch):
    _no_wait(monkeypatch)
    monkeypatch.setattr(
        hub_fetch, "github", lambda path, raw: "# L\n## Backup\n- [R](https://r.example) - r\n"
    )
    monkeypatch.setattr(
        hub_fetch,
        "fetch",
        lambda url, *_: json.dumps(
            [
                {
                    "url": "https://github.com/a/l",
                    "repository": {"pushed_at": "2026-12-01T00:00:00Z"},
                },
                {"url": "https://github.com/a/m", "repository": None},
                {"url": "https://x/../.."},
                "broken",
            ]
        ),
    )
    assert hub_fetch.list_("a/l")[0].section_address == "https://github.com/a/l#backup"
    budget = hub_fetch.Budget(50)
    assert hub_fetch.ecosystems_selection(budget, 100, 100) == {
        "a/l": "2026-12-01T00:00:00Z",
        "a/m": "",
    }
    assert budget.counter == 2


def test_markdown_tree_and_family_parts(monkeypatch):
    _no_wait(monkeypatch)
    monkeypatch.setattr(hub_fetch, "github", lambda path: f'{{"pushed_at": "{path}"}}')
    monkeypatch.setattr(
        hub_fetch,
        "raw",
        lambda repo, path: {
            "docs/dev.md": "# ► Dev\n- [T](https://t.example) - tool\n",
            "README.md": "[x](https://github.com/o/best-of-py) [y](https://github.com/o/other)",
            "collections/l/index.md": "---\nitems:\n - a/b\ndisplay_name: L\n---\n",
            "topics/go/index.md": "---\ndisplay_name: Go\n---\n",
        }[path],
    )
    monkeypatch.setattr(
        hub_fetch, "tree", lambda repo, pattern: ["collections/l/index.md", "topics/go/index.md"]
    )
    md = hub_fetch.chunks(
        {
            "name": "f",
            "form": "markdown",
            "repo": "f/e",
            "url": "https://f/",
            "files": ["dev"],
            "excluded": "(?i)x",
        },
        hub_fetch.Budget(0),
    )
    assert [(p.key, [s.section for s in p.read()]) for p in md] == [("f:dev", ["Dev"])]
    assert md[0].push == "repos/f/e"  # push date of the repository (faked: the requested path)
    arm = hub_fetch.chunks(
        {
            "name": "e",
            "form": "collection",
            "repo": "g/e",
            "url": "https://c",
            "pattern": r"collections/([^/]+)/index\.md",
            "page": "https://c/{}",
        },
        hub_fetch.Budget(0),
    )
    assert [(p.key, p.read()[0].section_address) for p in arm] == [("e:l", "https://c/l")]
    topic = hub_fetch.chunks(
        {
            "name": "k",
            "form": "topic",
            "repo": "g/e",
            "url": "https://t",
            "pattern": r"topics/([^/]+)/index\.md",
        },
        hub_fetch.Budget(0),
    )
    assert topic[0].read()[0].address == "https://github.com/topics/go"
    family = hub_fetch.chunks(
        {"name": "o/best-of", "form": "awesome-family", "pattern": "best-of-"}, hub_fetch.Budget(0)
    )
    assert [(p.hub, p.push) for p in family] == [("o/best-of-py", "repos/o/best-of-py")]
    monkeypatch.setattr(hub_fetch, "github", lambda _: (_ for _ in ()).throw(Unavailable("x")))
    assert hub_fetch.push("o/x") == ""  # if it cannot be read: empty, the part stays as it is


def test_collect_skips_notes_and_resumes(monkeypatch, tmp_path):
    called = []

    def read(name):
        called.append(name)
        if name == "bad":
            raise Unavailable("HTTP 404")
        return [hub_fetch.hub_text.Row("B", "https://h#b", name, f"https://{name}.example", "")]

    chunks = [
        hub_fetch.Part(name, "h", "https://h", lambda a=name: read(a)) for name in ("a", "bad", "c")
    ]
    monkeypatch.setattr(hub_fetch, "chunks", lambda hub, budget: chunks)
    path = tmp_path / "d.db"
    hub = {"name": "h", "license": ""}
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        assert hub_builder.collect(b, hub, hub_fetch.Budget(0))[0].startswith("bad: ")
        assert hub_builder.collect(
            b, hub, hub_fetch.Budget(0)
        )  # the part that could not be fetched is tried again
        assert called == ["a", "bad", "c", "bad"]
        monkeypatch.setattr(hub_builder, "SIZE_MAX", 0)
        b.execute("DELETE FROM done WHERE part = 'c'")
        with pytest.raises(hub_fetch.Stopped, match="MB"):
            hub_builder.collect(b, hub, hub_fetch.Budget(0))


def test_a_finished_part_is_saved_at_once_and_an_interrupt_does_not_take_it_back(
    monkeypatch, tmp_path
):
    """Resuming relies on a commit per part: a run cut at the second part keeps the first."""

    def interrupt():
        raise KeyboardInterrupt

    row = [hub_fetch.hub_text.Row("B", "https://h#b", "x", "https://x.example", "")]
    chunks = [
        hub_fetch.Part("a", "h", "https://h", lambda: row),
        hub_fetch.Part("b", "h", "https://h", interrupt),
    ]
    monkeypatch.setattr(hub_fetch, "chunks", lambda hub, budget: chunks)
    path = tmp_path / "d.db"
    with contextlib.closing(hub_builder.open_copy(path)) as b, pytest.raises(KeyboardInterrupt):
        hub_builder.collect(b, {"name": "h", "license": ""}, hub_fetch.Budget(0))
    with contextlib.closing(hub_builder.open_copy(path)) as b:
        assert b.execute("SELECT part FROM done").fetchall() == [("a",)]


def test_an_incremental_run_fetches_only_what_was_pushed_after_the_download_and_refresh_all(
    monkeypatch, tmp_path
):
    called = []
    row = [hub_fetch.hub_text.Row("B", "https://h#b", "x", "https://x.example", "")]
    pushes = {"old": "2026-12-01T09:00:00Z", "new": "2026-12-20T09:00:00Z", "unknown": ""}
    chunks = [
        hub_fetch.Part(name, "h", "https://h", lambda a=name: called.append(a) or row, push)
        for name, push in pushes.items()
    ]
    monkeypatch.setattr(hub_fetch, "chunks", lambda hub, budget: chunks)
    hub = {"name": "h", "license": ""}
    with contextlib.closing(hub_builder.open_copy(tmp_path / "d.db")) as b:
        hub_builder.collect(b, hub, hub_fetch.Budget(0))
        b.execute("UPDATE done SET date = '2026-12-10'")
        called.clear()
        hub_builder.collect(b, hub, hub_fetch.Budget(0))
        assert called == ["new"]  # only what was pushed after 10 December
        called.clear()
        hub_builder.collect(b, hub, hub_fetch.Budget(0), refresh=True)
        assert called == ["old", "new", "unknown"]


def test_the_cncf_part_is_fetched_again_once_a_week():
    """The CNCF data is rebuilt every day and has no push date: a part older than a week is
    fetched again."""
    p = hub_fetch.chunks(
        {"name": "cncf/landscape", "form": "cncf", "url": "https://l"}, hub_fetch.Budget(0)
    )[0]
    today = datetime.now(UTC).date()
    assert not hub_builder.is_current(p, (today - timedelta(days=hub_fetch.FRESH_DAYS)).isoformat())
    assert hub_builder.is_current(p, (today - timedelta(days=hub_fetch.FRESH_DAYS - 1)).isoformat())


def test_a_cut_list_of_files_is_an_error(monkeypatch):
    """What is missing in it would be deleted from the index."""
    answer = {"tree": [{"path": "docs/a.md"}], "truncated": False}
    monkeypatch.setattr(hub_fetch, "github", lambda *_: json.dumps(answer))
    assert hub_fetch.tree("o/r", r"docs/.*") == ["docs/a.md"]
    answer["truncated"] = True
    with pytest.raises(Unavailable, match="cut the list"):
        hub_fetch.tree("o/r", r"docs/.*")


def test_the_last_page_of_the_selection_is_read_too(monkeypatch):
    """150 lists are two pages of 100."""
    _no_wait(monkeypatch)
    pages = []
    monkeypatch.setattr(hub_fetch, "fetch", lambda url, *_: pages.append(url) or "[]")
    hub_fetch.ecosystems_selection(hub_fetch.Budget(50), 150, 100)
    assert [re.findall(r"[?&]page=(\d+)", url)[0] for url in pages] == ["1", "2", "1"]
