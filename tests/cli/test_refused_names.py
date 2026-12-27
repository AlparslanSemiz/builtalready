"""The promise of SECURITY.md at the network boundary: a name that the need refuses is in no address
that leaves the machine, whatever options stand beside it. Earlier tests looked at one path each,
and the leak came back on another one."""

import contextlib
import urllib.parse

import pytest

from builtalready.cli import find

NEEDS = [
    "log viewer, not Acme-vault",
    "log viewer not Acme-vault",
    "log viewer without our internal AcmeVault service",
    "log viewer other than AcmeVault",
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
