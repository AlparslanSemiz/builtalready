"""The last look before something leaves the machine."""

import pytest

from builtalready.infra import net, net_errors, outgoing, process


@pytest.fixture(autouse=True)
def _private():
    outgoing.guard(["Acme-Vault"])
    yield
    outgoing.guard([])


def test_no_address_with_a_private_word_is_opened(monkeypatch):
    monkeypatch.setattr(net, "OPENER", None)  # any use of it fails otherwise
    with pytest.raises(net_errors.Unavailable, match="marks as private"):
        net.fetch("https://registry.npmjs.org/-/v1/search?text=acme%20vault")


@pytest.mark.parametrize(
    ("command", "given"),
    [
        (["gh", "api", "-f", "q=acme vault in:name"], None),
        (["C:/tools/gh.exe", "api"], '{"q": "acme_vault"}'),
        (["codex", "exec"], "Need: a viewer for AcmeVault"),
        (["agy", "--sandbox", "-p=Need: a viewer for AcmeVault"], ""),
    ],
)
def test_no_process_gets_a_private_word(command, given, monkeypatch):
    monkeypatch.setattr(process, "_start", None)
    with pytest.raises(outgoing.NotSent):
        process.run(command, given=given)


def test_a_folder_with_the_word_does_not_stop_a_model():
    outgoing.check_process(["codex", "exec", "-C", "/home/acme-vault/x"], "Need: a log viewer")
