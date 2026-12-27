"""Where to start (pure): one tool, the command that installs it, why it is first and what to check
before it is taken. The list below it is for the reader who wants to compare; most want a decision.
It says no more than the row says: after a quick search "going by its description"."""

import re

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.install.ownership import NEW_PACKAGE
from builtalready.core.output_types import Package, Start
from builtalready.core.result import Result
from builtalready.core.view import render

COMMANDS = {
    "npm": "npm install",
    "pypi": "pip install",
    "rubygems": "gem install",
    "packagist": "composer require",
    "nuget": "dotnet add package",
    "pub": "dart pub add",
    "brew": "brew install",
    "brew --cask": "brew install --cask",
}
PACKAGE_NAME = re.compile(r"@?[A-Za-z0-9][\w./+@-]*")  # safe to type into any shell
OTHERS = 2  # names for "if it does not fit"
NO_PACKAGE = "no package is proven to be its own: follow its own install instructions"
LITTLE_USED = (
    "the package is unsigned and new or little used: is it the one its README tells you to install?"
)
# registries whose command depends on the use
IN_WORDS = {
    "cargo": "a Rust crate: `cargo add {0}` for your code, `cargo install {0}` if it is a program",
    "go": "a Go module: `go get {0}` for your code",
    "maven": "a Maven artifact: `{0}`",
}
SEVERAL = "it has several packages: see in its README which one you need"


def start(result: Result) -> Start | None:
    """The first tool to look at; None if nothing does the job or nobody looked."""
    rows = result["candidates"]
    judge = result.get("judge")
    if judge is not None:
        details = judge.get("details")
        if judge.get("verdict") not in ("use", "verify") or not details:
            return None
        chosen = next((row for row in rows if row["name"] == details["candidate"]), None)
        why = [f"proven by its own text: {'; '.join(details['proven'])}"]
        why = why if details["proven"] else []
        open_ones = details["exclusions_unknown"]
        check = [f"its text does not say: {text}" for text in open_ones]
        check += [f"not proven: {text}" for text in details["unknown"] if text not in open_ones]
        helpful = [row for row in rows if str(row.get("judge") or "").startswith(("fit", "job_"))]
    else:
        helpful = [row for row in rows if row.get("match") == "yes"]
        chosen = next(iter(helpful), None)
        why = ["does the job, going by its name and description"]
        check = ["your conditions: nobody checked them"] if render.unchecked_line(result) else []
    if chosen is None or chosen.get("archived"):
        return None
    # one with a warning ("not an open-source license") is no advice without the warning
    others = [row for row in helpful if row is not chosen and _is_advice(row)]
    return _of(chosen, (why, check), [row["name"] for row in others])


def _is_advice(row: Candidate) -> bool:
    """Is enough known to name it without a word more? Not for an npm name without a repository."""
    return isinstance(row.get("stars"), int) and not quality.split_notes(row)[1]


def _of(row: Candidate, points: tuple[list[str], list[str]], others: list[str]) -> Start:
    why, check = points
    facts = [use(row), render.metric(row, "license")]
    pushed = str(row.get("last_push", "?"))
    facts = [str(fact) for fact in facts if fact not in ("", "?", "none")]
    facts += [f"last push {pushed}"] if pushed != "?" else []
    command, doubt = install(row)
    if not command and not _breaks(row) and (image := _own_image(row)):
        why, doubt = [*why, f"its own container image: {image}"], ""
    _, warnings = quality.split_notes(row)
    found: Start = {
        "name": row["name"],
        "url": row["url"],
        "why": [*why, *([" · ".join(facts)] if facts else [])],
        "check": [*check, *warnings, *([doubt] if doubt else [])],
        "otherwise": others[:OTHERS],
    }
    if command:
        found["install"] = command
    return found


def use(row: Candidate) -> str:
    """The use in words; empty if it was counted for another package than the ones shown (the
    downloads of `@internationalized/number` say nothing about a date picker)."""
    text = str(render.metric(row, "usage")).removeprefix("? · ")
    return "" if "counted for" in text else text.replace("/month", " downloads/month")


def install(row: Candidate) -> tuple[str, str]:
    """(the command, what is in doubt about it), each empty if there is none."""
    if against := _breaks(row):
        return "", against
    packages = [package for package in row.get("packages") or [] if "outdated" not in package]
    if not packages:
        return "", ""
    # the next one is of another registry: a client in Python for a service in Go
    first = _in_its_language(packages)
    if not first["confirmed_by"]:
        return "", NO_PACKAGE
    if first.get("one_of_several"):
        return "", SEVERAL
    if not _is_safe(first, row):
        return "", LITTLE_USED
    said = IN_WORDS.get(first["manager"], "").format(first["name"]) if _is_plain(first) else ""
    return _command(first), said


def _breaks(row: Candidate) -> str:
    """Why no command is in order: a condition is broken, or the judge read the opposite of it but
    its quote is no proof. Empty without either."""
    if any(entry["state"] == "violated" for entry in row.get("evidence") or []):
        return "it breaks a condition"
    return f"the judge doubts a condition: {row.get('judge')}" if row.get("disputed") else ""


def _own_image(row: Candidate) -> str:
    """The image that a server is run from; its Go module or crate is not what anybody installs."""
    own = (image for image in row.get("images") or [] if image["confirmed_by"])
    return next((f"{image['name']}:{image.get('tag') or 'latest'}" for image in own), "")


def _in_its_language(packages: list[Package]) -> Package:
    """The first package; for a formula the package of the same name in a language's registry
    (`typescript`), which a project can depend on and which installs on Windows too."""
    first = packages[0]
    if not first["manager"].startswith("brew"):
        return first
    same = (one for one in packages[1:] if one["name"].lower() == first["name"].lower())
    return next((one for one in same if one["confirmed_by"] and one["manager"] in COMMANDS), first)


def _is_safe(package: Package, row: Candidate) -> bool:
    """Is a command to copy in order? Anybody can publish a free name that a manifest mentions and
    point it at the repository. So the origin is signed or checked by Homebrew, or the package is
    not young and many use it."""
    if package.get("signed") or package["confirmed_by"] in ("attestation", "homebrew"):
        return True
    if f"{NEW_PACKAGE} {package['name']} " in str(row.get("quality_notes") or ""):
        return False
    return package.get("much_used", False)


def _command(package: Package) -> str:
    """The command; empty for a registry whose command depends on the use (a crate is added or
    installed) and for a name that a shell could read as something else."""
    command = COMMANDS.get(package["manager"])
    return f"{command} {package['name']}" if command and _is_plain(package) else ""


def _is_plain(package: Package) -> bool:
    return PACKAGE_NAME.fullmatch(package["name"]) is not None


def lines(result: Result) -> list[str]:
    """The same as text. After a verdict only what its own lines do not say."""
    found = start(result)
    if found is None:
        return []
    command = [f"- install: {found['install']}"] if "install" in found else []
    if "judge" in result:
        return command
    said = [f"Start here: {found['name']}", *command, f"- why: {'; '.join(found['why'])}"]
    said += [f"- check first: {'; '.join(found['check'])}"] if found["check"] else []
    if found["otherwise"]:
        said.append(f"- if it does not fit: {', '.join(found['otherwise'])}")
    return said


def named_in_need(result: Result) -> str:
    """The line that a well-known tool which the need names ("a sitemap for my Next.js site") helps
    itself, else empty: then nothing has to be added."""
    # only a word written as a name: "date range picker" does not name react-component/picker
    given = re.findall(r"[A-Za-z0-9][\w.+#-]*", result.get("query", ""))[1:]
    words = {word.lower() for word in given if word != word.lower() or "." in word.strip(".")}
    for row in result["candidates"][:15]:
        own = row["name"].rsplit("/", 1)[-1].lower()
        names = {own, own.removesuffix(".js"), f"{own}.js"}
        if names & words and row.get("match") in ("yes", "part") and render.is_well_known(row):
            return f"You name {row['name']}: see first whether it does this itself."
    return ""
