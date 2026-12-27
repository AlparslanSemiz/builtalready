"""The promise of SECURITY.md at the network boundary: a name that the need refuses is in no address
that leaves the machine, whatever options stand beside it. Earlier tests looked at one path each,
and the leak came back on another one."""

import contextlib
import urllib.parse

import pytest

from builtalready.cli import check_tool, find

NEEDS = [
    "log viewer, not Acme-vault",
    "log viewer not Acme-vault",
    "log viewer without our internal AcmeVault service",
    "log viewer other than AcmeVault",
    "log viewer, we already have Acme-vault and do not want it",
    "log viewer but AcmeVault is out of the question",
]
OPTIONS = [
    [],
    ["--must", "MIT license"],
    ["--must-not", "requires Docker"],
    ["--must-not", "AcmeVault"],
    ["--job", "view log files"],
    ["--must", "offline", "--deep"],
    ["--json"],
]


@pytest.mark.parametrize("options", OPTIONS, ids=" ".join)
@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.usefixtures("fixed_sources")
def test_a_refused_name_is_in_no_address(need, options, web):
    with contextlib.suppress(SystemExit):  # an incomplete result has its own exit code
        find.main([need, "--no-model", *options])
    asked = [urllib.parse.unquote_plus(address).lower() for address in web.requests]
    assert any("log" in address and "viewer" in address for address in asked)
    assert not [address for address in asked if "acme" in address]


@pytest.mark.usefixtures("fixed_sources")
def test_a_need_of_nothing_but_a_refused_name_is_not_searched(web, capsys):
    with pytest.raises(SystemExit) as stopped:
        find.main(["without AcmeVault", "--no-model"])
    assert stopped.value.code == 2 and "say what the tool should do" in capsys.readouterr().err
    assert not [address for address in web.requests if "acme" in address.lower()]


@pytest.mark.parametrize("command", [[], ["check", "o/a"]])
def test_a_private_word_stops_the_run_before_anything_is_sent(command, web, tmp_path, monkeypatch):
    """No wording has to be understood for this one."""
    file = tmp_path / "config.toml"
    file.write_text('private = ["Acme-Vault"]\n', encoding="utf-8")
    monkeypatch.setenv("BUILTALREADY_CONFIG", str(file))
    run, words = (check_tool.main, ["o/a", "--must"]) if command else (find.main, [])
    with pytest.raises(SystemExit) as stopped:
        run([*words, "a viewer like our acmevault one"])
    assert stopped.value.code == 2
    assert web.requests == []


@pytest.mark.parametrize(
    ("condition", "call", "word"),
    [
        ('must_not = ["talks to acme vault"]', ["log viewer", "--deep"], "Acme-Vault"),
        ("", ["--spec-json", "spec.json"], "Şirket"),
    ],
)
def test_a_private_word_is_found_wherever_it_comes_from(request, condition, call, word):
    """In a condition of the user's own file, and in a file of the caller."""
    folder, patch = (request.getfixturevalue(name) for name in ("tmp_path", "monkeypatch"))
    web, screen = (request.getfixturevalue(name) for name in ("web", "capsys"))
    file = folder / "config.toml"
    words = f'private = ["Acme-Vault", "Şirket"]\n{condition}\n'
    file.write_text(words, encoding="utf-8")
    spec = '{"job": "log viewer", "must": ["reads Şirket logs"]}'
    (folder / "spec.json").write_text(spec, encoding="utf-8")
    patch.setenv("BUILTALREADY_CONFIG", str(file))
    patch.chdir(folder)
    with pytest.raises(SystemExit) as stopped:
        find.main(call)
    said = screen.readouterr().err
    assert stopped.value.code == 2 and "marks as private" in said and word in said
    assert web.requests == []


def test_a_stored_query_with_a_private_word_is_not_sent(web, tmp_path, monkeypatch, capsys):
    file = tmp_path / "config.toml"
    file.write_text('private = ["Acme-Vault"]\n', encoding="utf-8")
    monkeypatch.setenv("BUILTALREADY_CONFIG", str(file))
    monkeypatch.setattr(find, "in_house_queries", lambda _: ["acme vault log viewer"])
    with pytest.raises(SystemExit) as stopped:
        find.main(["--in-house", "viewer", "--no-model"])
    assert stopped.value.code == 2 and "marks as private" in capsys.readouterr().err
    assert web.requests == []
