"""Defaults from configuration files (pure; docs/configuration.md): what each key means.

A file sets standing conditions of every search: language, platform, conditions, license rules
and the own registry. They become the conditions that already exist (`spec_rules`): a license
rule is one `must` or `must_not` in the wording that `github_facts.license_state` decides from
GitHub's license field. The files are read in `infra.config`; nothing here touches a file."""

from typing import Any

from builtalready.core import github_facts, spec_rules

Layer = tuple[str, dict[str, Any]]  # (scope: "user", "project" or "variable"; the file's keys)


def unknown_licenses(values: dict[str, Any]) -> list[str]:
    """Return `key: id` for each license that names no family the license check knows."""
    return [
        f"{key}: {name}"
        for key in ("allow_licenses", "refuse_licenses")
        for name in values.get(key, [])
        if not github_facts.names_a_license(name)
    ]


def license_condition(names: list[str]) -> str:
    """The condition text of a license list: "licensed under MIT, Apache-2.0 or BSD-3-Clause"."""
    listed = ", ".join(names[:-1]) + f" or {names[-1]}" if len(names) > 1 else names[0]
    return f"licensed under {listed}"


def merge(layers: list[Layer]) -> tuple[dict[str, Any], dict[str, str]]:
    """Merge the files key by key, later layers first: a key of the project file replaces the
    same key of the user file (also a list), other keys stay. Return (values, key → scope)."""
    values: dict[str, Any] = {}
    origin: dict[str, str] = {}
    for scope, data in layers:
        values |= data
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


def conditions(values: dict[str, Any]) -> list[dict[str, str]]:
    """The conditions the defaults add to a spec, as {kind, text}."""
    data = spec_input(values)
    return [{"kind": kind, "text": text} for kind in spec_rules.LISTS for text in data[kind]]


def view(
    files: list[tuple[str, str]], keys: dict[str, str], values: dict[str, Any], judged: bool
) -> dict[str, Any]:
    """The `defaults` field of the result: the files (scope, path), the keys in effect with the
    scope of their file, the conditions they add, and whether a judge checks them in this run."""
    return {
        "files": [{"scope": scope, "path": path} for scope, path in files],
        "keys": keys,
        "conditions": conditions(values),
        "judged": judged,
    }


def line(view: dict[str, Any]) -> str:
    """The line above the table: the files, the keys in effect, the conditions and whether a
    judge checks them."""
    files = ", ".join(f"{entry['scope']} {entry['path']}" for entry in view["files"])
    text = f"Defaults from {files}: {', '.join(view['keys']) or 'none'}"
    if not view["conditions"]:
        return text
    listed = "; ".join(
        f"{spec_rules.LABEL[entry['kind']]}: {entry['text']}" for entry in view["conditions"]
    )
    checked = "checked by the judge" if view["judged"] else "not checked (no judge: use --deep)"
    return f"{text}. Conditions, {checked}: {listed}"
