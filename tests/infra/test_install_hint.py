from builtalready.infra import errors


def test_the_install_hint_keeps_the_extras_that_are_installed(monkeypatch):
    installed = {"fastembed"}
    monkeypatch.setattr(errors, "find_spec", lambda module: module if module in installed else None)
    hint = errors.install_command("mcp")
    assert "'builtalready[embeddings,mcp] @ git+https://" in hint  # a reinstall keeps only these
    installed.clear()
    assert "'builtalready[mcp] @" in errors.install_command("mcp")
