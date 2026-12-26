"""Shared by the tests of the model steps: a long need, a model answer and a fake `ask`."""

from builtalready.core.candidate import Candidate
from builtalready.core.result import Result
from tests import factories

SENTENCE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
SUGGESTION = {
    "queries": ["reverse proxy automatic https"],
    "names": ["caddy", "made-up-tool", "../x"],
}


def counting(answer):
    """Return a fake `ask` that gives (or raises) `answer`, and the list of prompts it got."""
    asked = []

    def ask(prompt):
        asked.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return ask, asked


def candidate(name: str, source: str = "hn") -> Candidate:
    """A row that one source found."""
    return factories.candidate(name, stars=1, sources=[source])


def result(candidates: list[Candidate]) -> Result:
    """The scan of the need `SENTENCE` before the model step."""
    return factories.result(*candidates, query=SENTENCE, sources_checked=["hn"])
