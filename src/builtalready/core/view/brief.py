"""Where to start (pure): one tool, the command that installs it, why it is first and what to check
before it is taken. The list below it is for the reader who wants to compare; most want a decision.
It says no more than the row says: after a quick search "going by its description"."""

import re
import sys
from collections.abc import Mapping
from typing import Any

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.install.ownership import (
    KNOWN_STARS,
    KNOWN_USES,
    NEW_PACKAGE,
    NEW_SIGNED,
)
from builtalready.core.install.registries import OF_LANGUAGE
from builtalready.core.judgment import github_facts, license_notes, prerequisites
from builtalready.core.output_types import Details, Package, Start
from builtalready.core.result import Result
from builtalready.core.safe_text import free_text
from builtalready.core.selection import exclusions
from builtalready.core.view import compared, render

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
PACKAGE_NAME = re.compile(r"@?[A-Za-z0-9][\w./+@-]*", re.ASCII)  # safe to type into any shell
MOBILE = re.compile(r"\b(?:android|ios|iphone|ipad)\b", re.IGNORECASE)
ENDED = ("deprecated", "withdrawn", "discontinued", "retired", "unmaintained")
OWN_JOB = "do what its own description says"  # the job when one tool is checked
BREW = "Homebrew is for macOS and Linux"
PART = "this installs `{}`, by its name maybe only a part of the project"
ONE_SIDED = (
    "the project uses the name {} ({}), but its registry page does not point back, so nothing "
    "proves that the package is its own: compare it with the README before you install it"
)
UNNAMED = (
    "you asked for the package {}: nothing here proves that it is still a package of this project, "
    "so look at its registry page first"
)
ASKED_OLD = "you asked for the package {}: its last release was on {}, the project has moved on"
OTHER_PACKAGE = "no command here: the packages of this project have other names than you asked for"
NOT_FOUND = "no package of it was found: follow its own install instructions"
NO_BREW = "it is on Homebrew (macOS and Linux): for Windows see its own install instructions"
ELSEWHERE = {"npm", "pypi", "cargo", "nuget"}  # registries that also carry programs for Windows
UNSIGNED = "; it also names {}: unsigned and little used, so compare it with its README first"
ON_WINDOWS = sys.platform == "win32"
OWN_CODE = " (its text shows only how your own code can do it)"
NAMED_TOO = "; it also names {}: see in its README which one you need"
OTHERS = 2  # names for "if it does not fit"
NO_PACKAGE = "no package is proven to be its own: follow its own install instructions"
LITTLE_USED = (
    "the package is unsigned, and new, little used or not counted: is it the one its README tells "
    "you to install?"
)
NEW_AND_SIGNED = (
    "the package is signed, but new, and hardly anybody knows the project yet: look at it before "
    "you install"
)
SIGNED_UNUSED = (
    "the package is signed, which proves where it comes from, but hardly anybody uses it: look at "
    "the project first"
)
AGELESS = (
    "many use the package, but it is unsigned and its age could not be read: is it the one its "
    "README tells you to install?"
)
# registries whose command depends on the use
IN_WORDS = {
    "cargo": "a Rust crate: `cargo add {0}` for your code, `cargo install {0}` if it is a program",
    "go": "a Go module: `go get {0}` for your code; a program is installed as its README says",
    "maven": "a Maven artifact: `{0}`",
}
WITHDRAWN = "no command: look in its README for what follows the deprecated package"
LEFT_BEHIND = "its package was left behind: see in its README what to install today"
MOVED = "its README says that the project moved: look there for the package of today, {}"
SEVERAL = "it has several packages: see in its README which one you need"


# "0 dependents" beside downloads: nothing depends on a program, and it reads like "nobody uses it"
NO_DEPENDENTS = re.compile(r" · 0 dependents\b")
Points = tuple[list[str], list[str]]  # why it is first, and what to check


def start(result: Result) -> Start | None:
    """The first tool to look at; None if nothing does the job or nobody looked."""
    rows, judge = result["candidates"], result.get("judge")
    if judge is None and result.get("only_one"):  # `builtalready check` compares nothing
        return _of(rows[0], ([], compared.short_lived(rows[0])), [])
    if judge is None:
        helpful = [row for row in rows if row.get("match") == "yes" and not row.get("archived")]
        # stable: else as ranked
        helpful = sorted(
            helpful,
            key=lambda row: (
                license_notes.contradicts(row),
                not render.is_solid(row),
                row.get("package_status") in ENDED,
                compared.is_new_and_unknown(row, helpful),
                compared.is_obscure(row, helpful),
                compared.is_less_precise(row, helpful),
            ),
        )
        chosen = next(iter(helpful), None)
        points = _by_description(result, helpful)
        if chosen and (passed := _passed_over(chosen, rows, helpful)):
            points[0].append(passed)
    else:
        details = judge.get("details")
        if judge.get("verdict") not in ("use", "verify") or not details:
            return None
        chosen = next((row for row in rows if row["name"] == details["candidate"]), None)
        points = _by_proof(details, judge.get("all_proven", []), chosen or {})
        helpful = [row for row in rows if str(row.get("judge") or "").startswith(("fit", "job_"))]
        proven = judge.get("all_proven", [])
        helpful.sort(  # stable
            key=lambda row: (row["name"] not in proven, not str(row.get("judge")).startswith("fit"))
        )
    if chosen is None or chosen.get("archived"):
        return None
    if judge is None and chosen.get("license") == "none":
        return None  # `render.no_whole_line` says why
    # one with a warning ("not an open-source license") is no advice without the warning
    others = [row for row in helpful if row is not chosen and _is_advice(row)]
    chosen = _for_language(chosen, asked_registries(result))
    if "docker" in exclusions.excluded(result):
        chosen = _without_image(chosen, points[0])
    found = _of(chosen, points, [row["name"] for row in others])
    is_mobile = MOBILE.search(str(result.get("query", ""))) is not None  # `pip install` is no help
    needs_other = "install" not in found and not _own_image(chosen) and not is_mobile
    if needs_other and (ready := _ready(others)):
        found["check"].append(ready)
    return found


def _passed_over(chosen: Candidate, rows: list[Candidate], helpful: list[Candidate]) -> str:
    """Why the list begins with another tool than the one to start with."""
    first = rows[0]
    if first is chosen or first.get("match") != "yes":
        return ""
    reasons = [
        ("its license breaks your rules", license_notes.contradicts(first)),
        ("it has no license or hardly any users", not render.is_solid(first)),
        ("its package was deprecated", first.get("package_status") in ENDED),
        ("it is new and far less known", compared.is_new_and_unknown(first, helpful)),
        ("hardly anybody uses it", compared.is_obscure(first, helpful)),
        (
            f"its texts do not name: {', '.join(first.get('not_named') or [])}",
            compared.is_less_precise(first, helpful),
        ),
    ]
    reason = next((text for text, applies in reasons if applies), "")
    return f"{first['name']} is first in the list, but {reason}" if reason else ""


def asked_registries(result: Result) -> frozenset[str]:
    """The registries of the languages that the need or a condition names: who asks for a Python
    library is not helped by `cargo add`, although the project is written in Rust."""
    spec = result.get("spec") or {}
    needed = [value["text"] for value in spec.get("must", [])]
    language = str((spec.get("language") or {}).get("value", ""))
    said = " ".join([str(result.get("query", "")), language, *needed]).casefold()
    words = set(re.findall(r"[a-z#]+", said)) - exclusions.excluded(result) - {"go", "c", "r"}
    return frozenset(
        manager for language, manager in OF_LANGUAGE.items() if language.casefold() in words
    )


def _for_language(row: Candidate, wanted: frozenset[str]) -> Candidate:
    """The tool with its proven package of an asked registry first, if it has one there."""
    packages = row.get("packages") or []
    if not packages or not wanted or packages[0]["manager"] in wanted:
        return row
    ahead = [one for one in packages if one["manager"] in wanted and one["confirmed_by"]]
    return {**row, "packages": [*ahead, *(one for one in packages if one not in ahead)]}


def _without_image(row: Candidate, why: list[str]) -> Candidate:
    """The tool for somebody who does not want Docker: its image is no reason to take it."""
    if (row.get("readme_exclusions") or {}).get("docker") == "optional":
        why.append("its README shows a way without docker")
    return {**row, "images": []}


def _ready(others: list[Candidate]) -> str:
    """The first of the shown others that a command installs here: a first pick without one
    (lychee on Windows) left the reader with homework only."""
    for row in others[:OTHERS]:
        if command := install(row)[0]:
            return f"no command for it here; {row['name']} has one: {command}"
    return ""


def _by_proof(details: Details, all_proven: list[str], row: Mapping[str, Any]) -> Points:
    """After a verdict: what the judge proved, and what stayed open."""
    proven, open_ones = details["proven"], details["exclusions_unknown"]
    proven = [text for text in proven if text != OWN_JOB]  # says nothing about the tool
    check = [
        f"not settled by its text: {text.removeprefix('not: ')}"
        f"{github_facts.dependency_note(text, row)}"
        for text in open_ones
    ]
    # what the judge warns of stands beside the tool, not only in its details
    warned = [text for text in details["verify"] if text not in details["unknown"]]
    risks = [text for text in details.get("risks", []) if not _is_settled(text, row)]
    open_musts = [text for text in details["unknown"] if text not in open_ones]
    check += [  # "X (the judge reported …)" says it already
        f"not proven: {text}{OWN_CODE if text in row.get('own_code', []) else ''}"
        for text in open_musts
        if not any(line.startswith(f"{text} (") for line in warned)
    ]
    check += [text for text in warned if text not in open_ones] + risks
    whole = [name for name in all_proven if name != details["candidate"]]
    if check and whole:
        check.append(f"every condition is proven for {', '.join(whole[:OTHERS])}")
    return [f"proven by its own text: {'; '.join(proven)}"] if proven else [], check


def _is_settled(risk: str, row: Mapping[str, Any]) -> bool:
    """Did a later step find what the judge missed? The package record of imgdupes says MIT."""
    is_open = str(row.get("license") or "none") in ("none", "NOASSERTION")
    in_record = bool(row.get("package_license")) and not row.get("odd_license")
    return risk in ("no license detected", "unclear license") and (in_record or not is_open)


def _by_description(result: Result, helpful: list[Candidate]) -> Points:
    """After a quick search: a model read names and descriptions; the README line that names the
    thing says more, and that none does is a reason to look."""
    unchecked = render.unchecked_line(result)
    why = [f"{'may do' if unchecked else 'does'} the job, going by its name and description"]
    check = compared.doubts(helpful)
    check += compared.better_known_parts(helpful[0], result["candidates"]) if helpful else []
    first = helpful[0] if helpful else {}
    if line := first.get("readme_line"):
        more = "" if line.rstrip('*_`"').endswith((".", "!", "?")) else " …"  # cut by the README
        why.append(f'its README says: "{free_text(line)}{more}"')
    if absent := first.get("not_named"):
        check.append(f"not mentioned in its description or README: {', '.join(absent)}")
    elif absent := first.get("unsaid"):
        check.append(
            f"its description and README do not say: {', '.join(absent)}; most of the others do"
        )
    return why, check + ([f"nobody checked {render.unchecked(result)}"] if unchecked else [])


def _is_advice(row: Candidate) -> bool:
    """Is enough known to name it without a word more? Not for an npm name without a repository."""
    stars = row.get("stars")
    if not isinstance(stars, int) or quality.split_notes(row)[1]:
        return False
    # a hardly known one would look recommended
    uses = row.get("monthly_downloads") or 0
    if stars >= KNOWN_STARS or uses >= KNOWN_USES:
        return True
    is_own = any(package["confirmed_by"] for package in row.get("packages") or [])
    return is_own and stars >= KNOWN_STARS / 2 and uses >= KNOWN_USES / 4  # zeyrek: 73 stars


def _of(row: Candidate, points: tuple[list[str], list[str]], others: list[str]) -> Start:
    why, check = points
    facts = [use(row), render.metric(row, "license")]
    pushed = str(row.get("last_push", "?"))
    facts = [str(fact) for fact in facts if fact not in ("", "?", "none")]
    facts += [f"last push {pushed}"] if pushed != "?" else []
    command, doubt = install(row)
    if not command and not _breaks(row) and (image := _own_image(row)):
        why = [*why, f"its own container image: {image}"]
        is_open = doubt in (NOT_FOUND, NO_PACKAGE) or doubt.startswith(
            ONE_SIDED.split("{", maxsplit=1)[0]
        )
        doubt = "" if is_open else doubt  # a server needs no package
    _, warnings = quality.split_notes(row)
    own = maturity(row)
    own = "" if any("calls itself" in line for line in check) else own
    more = [fork(row), own, unnamed(row), doubt, _young_successor(row)]
    found: Start = {
        "name": row["name"],
        "url": row["url"],
        "why": [*why, *([" · ".join(facts)] if facts else [])],
        "check": list(dict.fromkeys([*check, *warnings, *filter(None, more)])),
        "otherwise": others[:OTHERS],
    }
    if command:
        found["install"] = command
    return found


def maturity(row: Candidate) -> str:
    """What the README says of its own state; a `check` had said "no warnings" of an alpha."""
    return prerequisites.maturity_note(said) if (said := row.get("maturity")) else ""


def unnamed(row: Candidate) -> str:
    """The package that `check` was asked for, if it is none of the project's proven ones."""
    asked = row.get("asked_package", "")
    for one in row.get("packages") or []:
        if one["name"].lower() == asked.lower() and "outdated" in one:
            return ASKED_OLD.format(asked, one["outdated"])
    own = {one["name"].lower() for one in row.get("packages") or [] if one["confirmed_by"]}
    return UNNAMED.format(asked) if asked and asked.lower() not in own else ""


def fork(row: Candidate) -> str:
    """Whose copy it is: a fork shows the description and the license of the original."""
    return f"it is a fork of {parent}, not the original" if (parent := row.get("fork_of")) else ""


def _young_successor(row: Candidate) -> str:
    """`@dnd-kit/react` 0.5 follows `@dnd-kit/core` 6, which most still use."""
    name, version = (*(row.get("package") or ()), None, None)[:2]
    packages = row.get("packages") or []
    left = [package["name"] for package in packages if "outdated" in package]
    first = ownership.installed(row)
    if not left or not first or first["name"] != name or not str(version).startswith("0."):
        return ""
    return f"version {version} is an early one; it replaces {left[0]}, which gets no new releases"


def use(row: Candidate) -> str:
    """The use in words; empty if it was counted for another package than the ones shown (the
    downloads of `@internationalized/number` say nothing about a date picker)."""
    text = str(render.metric(row, "usage")).removeprefix("? · ")
    text = NO_DEPENDENTS.sub("", text)
    return (
        ""
        if "counted for" in text or "an outdated package" in text
        else text.replace("/month", " downloads/month")
    )


def install(row: Candidate) -> tuple[str, str]:
    """(the command, what is in doubt about it), each empty if there is none."""
    if against := _breaks(row) or _gone(row):
        return "", against
    packages = [package for package in row.get("packages") or [] if "outdated" not in package]
    if not packages:
        return "", LEFT_BEHIND if row.get("packages") else NOT_FOUND
    asked = row.get("asked_package", "").lower()
    if asked and asked not in {one["name"].lower() for one in packages}:
        return "", OTHER_PACKAGE
    if ON_WINDOWS and packages[0]["manager"].startswith("brew"):
        return _without_brew(packages, row)
    # the next one is of another registry: a client in Python for a service in Go
    return _install_first(packages, row)


def _without_brew(packages: list[Package], row: Candidate) -> tuple[str, str]:
    """`install` where Homebrew does not run: the first other package that a command installs, else
    the README's own command for Windows, else a sentence of `IN_WORDS`."""
    found = [
        _install_first([one], row) for one in packages if not one["manager"].startswith("brew")
    ]
    ready = next((answer for answer in found if answer[0]), None)
    is_whole = ready is not None and not ready[1].startswith(PART.split("`", maxsplit=1)[0])
    if ready and is_whole:
        return ready
    if own := row.get("windows_command"):
        return own, ""
    if ready:  # `mappy`, the Python binding of minimap2, is not the program
        return "", f"{NO_BREW}; {ready[0]} is by its name maybe only a part"
    if said := next((answer for answer in found if answer[1].startswith("a ")), None):
        return said
    others = [one for one in packages if one["confirmed_by"] and _is_plain(one)]
    others = [one for one in others if not ownership.is_other_name(one["name"], row["name"])]
    others = [one for one in others if one["manager"] in ELSEWHERE]
    named = ", ".join(f"{one['name']} ({one['manager']})" for one in others)
    is_doubtful = any(not one.get("signed") and not one.get("much_used") for one in others)
    return "", NO_BREW + (UNSIGNED if is_doubtful else NAMED_TOO).format(
        named
    ) if named else NO_BREW


def _gone(row: Candidate) -> str:
    if home := row.get("new_home"):
        return MOVED.format(home)
    return WITHDRAWN if row.get("package_status") == "withdrawn" else ""


def _install_first(packages: list[Package], row: Candidate) -> tuple[str, str]:
    first = _in_its_language(packages)
    if not first["confirmed_by"] or first.get("one_of_several"):
        if first.get("one_sided"):
            return "", ONE_SIDED.format(first["name"], first["manager"])
        return "", SEVERAL if first["confirmed_by"] else NO_PACKAGE
    if not _is_safe(first, row):
        if first.get("signed"):
            return "", NEW_AND_SIGNED
        is_ageless = first.get("much_used", False) and "first_published" not in first
        return "", AGELESS if is_ageless and not _is_new(first, row) else LITTLE_USED
    hardly = SIGNED_UNUSED if first.get("signed") and _is_hardly_used(row) else ""
    part = PART.format(first["name"]) if _is_maybe_a_part(first, row) else ""
    if not first["manager"].startswith("brew"):
        command = _command(first)
        said = [part if command else "", hardly if command else "", _in_words(first, row)]
        return command, "; ".join(filter(None, said))
    said = [BREW, part, *(_in_words(one, row) for one in packages)]
    return _command(first), "; ".join(filter(None, said))


def _is_maybe_a_part(package: Package, row: Candidate) -> bool:
    """`kubernetes-cli` is the client of kubernetes/kubernetes, not all of it."""
    is_client = package["manager"].startswith("brew") and package["name"].endswith("-cli")
    is_client = is_client and "cli" not in row["name"].rsplit("/", 1)[-1].lower()
    if row.get("main_package") == package["name"]:
        return False
    return is_client or ownership.is_other_name(package["name"], row["name"])


def _is_hardly_used(row: Candidate) -> bool:
    stars, uses = row.get("stars"), row.get("monthly_downloads")
    is_known = isinstance(stars, int) and stars >= KNOWN_STARS
    if uses is None and ((row.get("total_downloads") or 0) >= KNOWN_USES or row.get("dependents")):
        return False
    return not is_known and (uses or 0) < KNOWN_USES  # no count at all is no sign of use either


def _in_words(package: Package, row: Candidate) -> str:
    """The sentence for a registry whose command depends on the use. It holds a command to copy, so
    the same proof is asked for as for any other one."""
    text = IN_WORDS.get(package["manager"], "")
    if not text or not package["confirmed_by"] or package.get("one_of_several"):
        return ""
    return text.format(package["name"]) if _is_plain(package) and _is_safe(package, row) else ""


def _breaks(row: Candidate) -> str:
    """Why no command is in order: a condition is broken, or the judge read the opposite of it but
    its quote is no proof. Empty without either."""
    if any(entry["state"] == "violated" for entry in row.get("evidence") or []):
        return "it breaks a condition"
    if not row.get("disputed"):
        return ""
    # "job_proven (not proven: …): its reason"; the conditions stand in lines of their own
    reason = str(row.get("judge") or "").rsplit("): ", 1)[-1]
    return f"the judge doubts a condition: {reason}"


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
    not young and many use it. A signed one must not be new either, unless its project is
    established (`ownership.young`)."""
    if package["confirmed_by"] == "homebrew":
        return True
    if package.get("signed") or package["confirmed_by"] == "attestation":
        return not _is_new(package, row)
    # the path is an address of the project, no free name, which proves the origin and no more
    if package["manager"] == "go":
        return bool(package["confirmed_by"]) and not _is_hardly_used(row)
    if _is_new(package, row):
        return False
    return package.get("much_used", False) and "first_published" in package  # its age is known


def _is_new(package: Package, row: Candidate) -> bool:
    label = NEW_SIGNED if package.get("signed") else NEW_PACKAGE
    warning = f"{label} {package['name']} ({package['manager']})"
    return warning in str(row.get("quality_notes") or "")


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
        licenses = {row["name"]: str(row.get("license", "?")) for row in result["candidates"]}
        others = [  # without "(license file)": where it comes from stands in the list
            f"{name} ({licenses.get(name, '?').split(' (')[0]})" for name in found["otherwise"]
        ]
        said.append(f"- if it does not fit: {', '.join(others)}")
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
            return (
                f"The need has the name of {row['name']} in it: if you use that, see first whether "
                "it does this itself."
            )
    return ""
