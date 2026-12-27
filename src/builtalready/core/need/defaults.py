"""Defaults from configuration files (pure; docs/configuration.md): what each key means.

A file sets standing conditions of every search: language, platform, conditions, license rules
and the own registry. They become the conditions that already exist (`spec_rules`): a license
rule is one `must` or `must_not` in the wording that `github_facts.license_state` decides from
GitHub's license field. A project file comes with a cloned repository, so it may set only closed
values: no free text reaches a model prompt from it (`FREE_TEXT`). The files are read in
`infra.config`; nothing here touches a file."""

import re
from typing import Any

from builtalready.core.need import spec_rules
from builtalready.core.output_types import Defaults, DefaultsCondition, Scope

Layer = tuple[Scope, dict[str, Any]]  # (scope: "user", "project" or "variable"; the file's keys)


FREE_TEXT = (
    "must",
    "must_not",
    "private",
)  # only in the user file or the file named by the variable
PORTABLE_PATH = re.compile(r"(?!\.+(?:/|\Z))[\w.-]+(?:/(?!\.+(?:/|\Z))[\w.-]+)*", re.ASCII)
PATH_MAX = 200  # characters of a project file's registry path
LICENSES = {name.casefold(): name for name in (
    "MIT", "Apache", "BSD", "ISC", "Unlicense", "Zlib", "0BSD", "CC0", "WTFPL", "MPL", "EPL",
    "LGPL", "GPL", "AGPL", "EUPL", "permissive", "copyleft",
)}  # fmt: skip  # families that `github_facts.license_state` decides exactly


def problems(scope: str, data: dict[str, Any]) -> list[str]:
    """Return what a file may not say: free text in a project file (also as a registry path: only
    a short relative path of letters, digits, `.`, `_` and `-`), a license name that is not a
    family the license check decides exactly (an SPDX id such as GPL-2.0 would stand for every GPL
    version, MIT-0 for MIT)."""
    found = [
        f"{key}: free text may stand only in the user file or in the file named by the variable"
        for key in FREE_TEXT
        if scope == "project" and key in data
    ]
    path = data.get("registry")
    if scope == "project" and isinstance(path, str) and not _portable(path):
        found.append(
            f"registry: a project file names its registry by a relative path of at most {PATH_MAX}"
            " characters: letters, digits, '.', '_' and '-', parts separated by '/'"
        )
    return found + [
        f"{key}: {name} is not one of {', '.join(LICENSES.values())}"
        for key in ("allow_licenses", "refuse_licenses")
        for name in data.get(key, [])
        if name.casefold() not in LICENSES
    ]


def _portable(path: str) -> bool:
    """Tell whether a path is relative and made of portable parts, none of them only dots."""
    return len(path) <= PATH_MAX and PORTABLE_PATH.fullmatch(path) is not None


def license_condition(names: list[str]) -> str:
    """The condition text of a license list: "licensed under MIT, Apache or BSD"."""
    families = [LICENSES[name.casefold()] for name in names]
    if len(families) == 1:
        return f"licensed under {families[0]}"
    return f"licensed under {', '.join(families[:-1])} or {families[-1]}"


def merge(layers: list[Layer]) -> tuple[dict[str, Any], dict[str, Scope]]:
    """Merge the files key by key, later layers first: a key of the project file replaces the
    same key of the user file (also a list), other keys stay;
    refused licenses add up. Return (values, key → scope)."""
    values: dict[str, Any] = {}
    origin: dict[str, Scope] = {}
    for scope, data in layers:
        refused = [*values.get("refuse_licenses", []), *data.get("refuse_licenses", [])]
        values |= data
        if refused:  # a rule of the user that a cloned project must not drop
            values["refuse_licenses"] = list(dict.fromkeys(refused))
        origin |= dict.fromkeys(data, scope)
    return values, origin


def spec_input(values: dict[str, Any]) -> dict[str, Any]:
    """The defaults as a caller's partial spec (`spec_rules.from_input`; everything "stated"):
    language, platform, conditions, and each license list as one more condition."""
    data: dict[str, Any] = {key: values[key] for key in spec_rules.CHOICES if key in values}
    data["must"] = list(values.get("must", []))
    data["must_not"] = list(values.get("must_not", []))
    if allowed := values.get("allow_licenses"):
        data["must"].append(license_condition(allowed))
    if refused := values.get("refuse_licenses"):
        data["must_not"].append(license_condition(refused))
    return data


def conditions(values: dict[str, Any]) -> list[DefaultsCondition]:
    """The conditions the defaults add to a spec, as {kind, text}."""
    data = spec_input(values)
    return [{"kind": kind, "text": text} for kind in spec_rules.LISTS for text in data[kind]]


def view(
    files: list[tuple[Scope, str]], keys: dict[str, Scope], values: dict[str, Any], judged: bool
) -> Defaults:
    """The `defaults` field of the result: the files (scope, path), the keys in effect with the
    scope of their file, the conditions they add, and whether a judge checks them in this run."""
    return {
        "files": [{"scope": scope, "path": path} for scope, path in files],
        "keys": keys,
        "conditions": conditions(values),
        "judged": judged,
    }


def line(view: Defaults) -> str:
    """The line above the table: the files, the keys in effect, the conditions and whether a
    judge checks them."""
    files = ", ".join(f"{entry['scope']} {entry['path']}" for entry in view["files"])
    text = f"Defaults from {files}: {', '.join(view['keys']) or 'none'}"
    if not view["conditions"]:
        return text
    listed = "; ".join(
        f"{spec_rules.LABEL[entry['kind']]}: {entry['text']}" for entry in view["conditions"]
    )
    checked = "checked by the judge" if view["judged"] else "not checked (no verdict: use --deep)"
    return f"{text}. Conditions, {checked}: {listed}"


def private_word(values: dict[str, Any], texts: list[str]) -> str:
    """The first `private` word of the user that one of the texts contains, else empty. "Acme-Vault"
    is found in "acme vault" and "AcmeVaults" too."""
    said = " ".join(re.sub(r"[\W_]+", "", text.casefold()) for text in texts)
    words = [str(word) for word in values.get("private", [])]
    return next((w for w in words if (p := re.sub(r"[\W_]+", "", w.casefold())) and p in said), "")
