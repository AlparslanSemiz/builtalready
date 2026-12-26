"""Tool names from the model are looked up exactly in the local catalog; made-up ones drop."""

from builtalready.sources.local import catalog_names


def test_name_resolution_is_exact_and_skips_bad_formats(with_model):
    found = catalog_names.resolve_names(
        ["Baska/Caddy", "b_c", "a b", "caddy", "x;y"], path=with_model
    )
    assert [a["name"] for a in found] == [
        "baska/caddy",
        "a/b_c",
        "caddyserver/caddy",
    ]  # "a b" → no a-b; b_c does not match a/bxc (99999 stars); "caddy" is added once
    assert (
        catalog_names.resolve_names(["caddyserver/caddy", "caddy"])
        and len(catalog_names.resolve_names(["caddy", "caddy"])) == 1
    )


def test_on_a_name_clash_the_repo_matching_the_need_wins_else_none(with_model):
    """ "caddy" is in two repos: the one whose description overlaps the need wins (even with
    fewer stars); with no overlap it is ambiguous and gives no candidate. "owner/name" and a
    single match ignore the need."""
    copy = [{"copy"}]
    assert [a["name"] for a in catalog_names.resolve_names(["caddy"], copy)] == ["baska/caddy"]
    assert catalog_names.resolve_names(["caddy"], [{"database"}]) == []
    assert [
        a["name"] for a in catalog_names.resolve_names(["caddyserver/caddy", "b_c"], [{"x"}])
    ] == [
        "caddyserver/caddy",
        "a/b_c",
    ]
