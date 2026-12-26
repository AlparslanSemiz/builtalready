# Testing

```bash
uv run pytest                      # everything; no network, no model
uv run pytest tests/core           # the rules only, in seconds
uv run pytest -k "exit_code"       # by name
uv run pytest -m smoke             # calls a real model CLI
uv run pytest -m live              # asks real registries
```

Three groups do not depend on each other and take about the same time. Run them in separate terminals to save time:

```bash
uv run pytest tests/cli tests/infra tests/llm
uv run pytest tests/core tests/eval tests/news tests/builders
uv run pytest tests/search tests/sources tests/test_*.py     # PowerShell: (ls tests/test_*.py)
```

## Where a test goes

`tests` has the same folders as `src/builtalready`: a rule of `core/judgment` is tested in `tests/core/judgment`. One file
covers one subject, and its name says which. A file of more than about 300 lines usually has two subjects.

| Kind | Where |
|---|---|
| a rule (no network, no files) | `tests/core`, with a table of examples (`pytest.mark.parametrize`) |
| what is read from a service, and what happens when it fails | `tests/sources`, `tests/llm` |
| a whole search inside the test process | `tests/search` |
| the command: options, output, exit codes, signals, damaged files | `tests/cli`; `test_child_process.py` starts the real command |
| hostile text and paths from outside | `tests/test_security.py` |
| the documentation agrees with the code | `tests/test_documentation.py` |

## What is faked

The fixture `offline` in `tests/conftest.py` applies to every test: a test that would reach the network, a model or your own
configuration fails with a message. A test installs only the fake it needs:

| Need | Use |
|---|---|
| a candidate, a result or a GitHub answer | `tests/factories.py`; name only the fields that the test is about |
| all public services at once | the fixture `web` (`tests/fake_web.py`); one source can be made to fail |
| services that answer, but find nothing | the fixture `empty_network` |
| real answers, recorded once | the fixture `recorded_network` (`tests/recorded.py`) |
| batched GitHub reads through `gh` | `tests/fake_gh.py` |
| a small hub index | the fixture `index` |

`offline` also turns two things off that a real search has: the relevance check (`BUILTALREADY_RELEVANCE=0`, a model call) and
what `cli.find` switches on (answers kept on disk, batched GitHub reads). A test of a whole search that is about one of them must
turn it on, as `tests/llm/test_relevance.py` and `tests/sources/github/test_github_batch.py` do. Every value that a module keeps
for the whole run ("Switches" in [architecture.md](architecture.md)) is set with `monkeypatch`, or `offline` resets it; else one
test changes the next.

A search runs inside `disk_cache.run_scope()`, which keeps every answer until the search ends. A test that calls a step alone,
such as `enrich.refresh`, needs `with disk_cache.run_scope():` around it: without it the step finds no answers, and nothing
changes or fails.

Replace the lowest layer (the web request, the program), not the function next to the one you test. The test then still
checks the code between them.

## A good test

- It fails when the behaviour breaks, and it still passes when the code is only rearranged.
- Its name is a sentence that says what holds: `test_a_language_becomes_the_filter`.
- A bug fix starts with a test that fails. Run it before you change the code.
- It checks the result that a user or a caller sees, not that some function was called.

## Does a test find mistakes?

Coverage only says that a line ran. To see whether the tests notice a mistake, put one into a copy of the code: turn `<` into
`<=`, remove a `not`, change a number. Then run the tests of that module. If all of them pass, a test is missing, or the line
does nothing. Tools such as [mutmut](https://github.com/boxed/mutmut) and
[cosmic-ray](https://github.com/sixty-north/cosmic-ray) do this for many lines.

In December 2026, 504 such mistakes were made across the package and the tests noticed 454 (90 %). Most of the others change
nothing that a user could see, or move a limit by one. Less obvious mistakes, chosen by hand (a wrong order, a lost note, the
smaller of two counts), are noticed less often: 18 of 27 in one review, and 36 of 60 in another before tests were written for
them. So a green run does not prove a subtle change right. This is a check now and then, not a part of CI.

## Platforms

Windows and Linux differ in how processes stop, in links and in file modes. Such tests are marked with `skipif` and a reason,
which pytest prints at the end. A change in `infra/process*.py` must be tested on both.
