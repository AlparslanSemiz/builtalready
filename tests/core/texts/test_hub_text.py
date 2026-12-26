"""Hub index readers: a common row from every format; section path, GitHub first, excluded
sections, noise addresses, the Stack Exchange score filter, and personal fields left unread."""

import re
import time

import pytest

from builtalready.core.texts import hub_text, plain_text
from builtalready.core.texts.recipe_text import github_name

SEP = hub_text.SECTION_SEPARATOR

MD = """# Awesome X
## Contents
- [Backup](#backup)
## ► Backup
* ⭐ **[Restic](https://restic.net/)** - Fast backups / [GitHub](https://github.com/restic/restic)
- [Borg](https://borgbackup.org) - Dedup ![b](https://img.shields.io/x.svg)
### Cloud
- [Rclone](https://rclone.org) - Sync to cloud
```
- [Code](https://code.example) - inside a code block
```
## Torrent Sites
- [Bad](https://bad.example) - download
| [Table](https://table.example) | table row |
"""


def test_markdown_section_path_github_first_and_excluded_sections():
    rows = list(hub_text.markdown(MD, "https://h.example/x", re.compile("(?i)torrent")))
    assert [s.name for s in rows] == ["Restic", "Borg", "Rclone"]
    restic, borg, rclone = rows
    assert restic.section == f"Awesome X{SEP}Backup"
    assert restic.address == "https://github.com/restic/restic"
    assert restic.description.startswith("Fast backups") and restic.section_address.endswith(
        "#backup"
    )
    assert borg.address == "https://borgbackup.org" and "shields" not in borg.description
    assert rclone.section == f"Awesome X{SEP}Backup{SEP}Cloud"
    # without the filter, all rows
    assert [s.name for s in hub_text.markdown(MD, "k")][-2:] == ["Bad", "Table"]


def test_cncf_primary_repository_or_else_homepage():
    item = {
        "category": "Provisioning",
        "subcategory": "Automation",
        "name": "Airship",
        "homepage_url": "https://airshipit.org/",
        "repositories": [{"url": "https://github.com/airshipit/treasuremap"}],
    }
    addresses = [
        getattr(hub_text.cncf(m), "address", None) for m in (item, item | {"repositories": None})
    ]
    assert addresses == ["https://github.com/airshipit/treasuremap", "https://airshipit.org/"]
    assert hub_text.cncf({"name": "no address"}) is None


def test_plain_yaml_collection_and_topic():
    collection = (
        "---\nitems:\n - psf/black\n - https://x.example/t\n - bad path\n"
        "display_name: Linters\n---\nClean code tools.\n"
    )
    rows = hub_text.collection(collection, "https://github.com/collections/l", "l")
    assert [(s.section, s.address) for s in rows] == [
        ("Linters", "https://github.com/psf/black"),
        ("Linters", "https://x.example/t"),
    ]
    assert rows[0].description == "Clean code tools."
    oss = "id: 1\nname: GA Alternative\nitems:\n  - matomo-org/matomo\n"
    assert hub_text.collection(oss, "https://o.example", "1-ga")[0].section == "GA Alternative"
    topic = hub_text.topic(
        "---\ndisplay_name: Docker\nshort_description: Containers.\n---\nMore.", "docker"
    )
    assert topic.address == topic.section_address == "https://github.com/topics/docker"
    assert topic.description == "Containers. More."


def test_csv_row():
    fields = {
        "category": "dev",
        "name": "t",
        "git": "https://github.com/a/t",
        "homepage": "",
        "description": "d",
    }
    s = hub_text.csv_row(fields, "https://k")
    assert s == hub_text.Row("dev", "https://k#dev", "t", "https://github.com/a/t", "d")
    assert hub_text.csv_row({"name": "no address"}, "k") is None
    two = hub_text.csv_row(
        {"name": "t", "git": "https://g.example", "homepage": "https://h.example"}, "k"
    )
    assert two and two.address == "https://g.example"  # repository before homepage


def test_question_score_filter_noise_and_personal_fields():
    answer = '<a href="https://restic.net/">Restic</a> and <a href="https://stackoverflow.com/q/1">SO</a>'
    question = {
        "link": "https://softwarerecs.stackexchange.com/questions/1",
        "title": "Need &amp; a tool",
        "body": "<p>I want <b>backup</b></p>",
        "owner": {"display_name": "Asker Name"},
        "answers": [
            {"score": 3, "body": answer, "owner": {"display_name": "Answerer"}},
            {"score": 0, "body": '<a href="https://zero.example">Zero</a>'},
            {"score": 2},
            "broken",
        ],
    }
    rows = hub_text.question(question)
    assert [s.name for s in rows] == ["Need & a tool", "Restic"]
    assert rows[0].address == rows[0].section_address  # the question: a source to mine
    assert rows[1].description == "Need & a tool I want backup"
    assert not any("Asker" in str(s) or "Answerer" in str(s) for s in rows)
    assert hub_text.question({"link": "ftp://x"}) == []


def test_key_and_is_http():
    assert hub_text.key("https://GitHub.com/Restic/Restic/") == "restic/restic"
    assert hub_text.key("https://www.Borg.org/Docs/") == "borg.org/docs"
    assert not hub_text.is_http("https://img.shields.io/x") and not hub_text.is_http("mailto:a@b")
    assert hub_text.is_http("http://a.example/x")


def test_generic_link_text_is_no_name_and_query_is_a_separate_page():
    md = (
        "## R\n- [[Paper](https://p.example/x)] [Tool](https://t.example) - d\n"
        "- [GitHub](https://g.example)\n"
    )
    assert [(s.name, s.address) for s in hub_text.markdown(md, "k")] == [
        ("Tool", "https://t.example")
    ]
    assert hub_text.key("https://o.example/f?id=1") != hub_text.key("https://o.example/f?id=2")
    assert hub_text.is_general("📄 Paper:") and not hub_text.is_general("Papers With Code")
    assert hub_text.is_general("Link") and hub_text.is_general("URL")
    assert [
        s.section for s in hub_text.markdown("## Backup ## \n- [T](https://t.example)", "k")
    ] == ["Backup"]


def test_best_of_html_row():
    md = (
        '## Data\n<details><summary><b><a href="https://github.com/ijl/orjson">orjson</a></b> '
        '(🥈34) - Fast JSON. <code><a href="http://bit.ly/x">Apache-2</a></code></summary>\n'
    )
    (s,) = hub_text.markdown(md, "https://github.com/o/best-of-python")
    assert (s.name, s.address, s.section) == ("orjson", "https://github.com/ijl/orjson", "Data")
    assert s.description.startswith("orjson (🥈34) - Fast JSON")


@pytest.mark.parametrize(
    ("address", "safe"),
    [
        ("https://borgbackup.org", True),
        ("https://docs.example.com/tools/x?y=1#z", True),
        ("https://xn--bcher-kva.example", True),
        ("http://borgbackup.org", False),
        ("javascript:alert(1)", False),
        ("https://user:pw@example.com", False),
        ("https://user@example.com", False),
        ("https://example.com:8443/x", False),
        ("https://127.0.0.1/x", False),
        ("https://2130706433/", False),
        ("https://[::1]/", False),
        ("https://localhost/x", False),
        ("https://a.localhost/x", False),
        ("https://example.com\\@evil.com", False),
        ("https://exa mple.com", False),
        ("https://example.com/\x1b2J", False),
        ("https://example.com/a\\b", False),
        ("https://example.com/" + "a" * 490, False),
        ("https://example.com/a)](javascript:x)", False),  # cannot break a Markdown link
        (None, False),
    ],
)
def test_safe_address(address, safe):
    assert hub_text.safe_address(address) is safe


BAD_ROWS = [  # known bad input for each pattern (seconds per line with older patterns)
    "# x" + " " * 40_000 + "y",  # TITLE: lazy group and trailing spaces
    "# x" + " #" * 20_000 + "y",
    "- [a](https://a.example) " + "<" * 40_000,  # LABEL
    "- " + "<a " * 13_000,  # HTML_LINK
    "- " + '<a href="https://x.example">' * 1_500,
    "- " + "[a](https://x" * 3_000,  # LINK
    "- " + "[" * 40_000,
    "- [a](https://a.example) " + "a" * 40_000,  # the pattern that looks for GitHub addresses
    "- [a](https://a.example) " + "/ " * 20_000 + "x",  # MARK
    "- x" + " " * 40_000 + "y",  # YAML_ITEM
]


def test_hostile_large_document_takes_linear_time():
    """A hostile 1 MB README, YAML and Stack Exchange body are parsed in about a second (the test
    limit is loose so a slow machine passes while a quadratic pattern still fails); each pattern
    is linear even without the line limit; a long line is cut at `ROW_LENGTH`."""
    document = "\n".join(BAD_ROWS + [s[:4000] for s in BAD_ROWS] * 20)[:800_000]
    document += "\n" + "<" * 200_000  # an unclosed tag at the end, also in one field
    head = time.perf_counter()
    rows = list(hub_text.markdown(document, "https://k.example"))
    hub_text.plain_yaml("items:\n" + document)
    hub_text.question(
        {
            "link": "https://q.example/1",
            "title": document,
            "body": document,
            "answers": [{"score": 2, "body": document}],
        }
    )
    for row in BAD_ROWS:  # pattern by pattern, without the line limit
        hub_text.TITLE.match(row)
        plain_text.YAML_ITEM.match(row)
        github_name(row)
        hub_text.plain(row, len(row))
        list(hub_text.HTML_LINK.finditer(row))
    assert time.perf_counter() - head < 3
    assert len(rows) > 20
    late = "- " + "x" * plain_text.ROW_LENGTH + " [Late](https://late.example)"
    assert list(hub_text.markdown(f"# B\n{late}", "https://k")) == []
