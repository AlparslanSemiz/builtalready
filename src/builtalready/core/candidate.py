"""The candidate row (pure): one tool on its way through a search. It is the central data of the
package: the sources create it, later steps add fields, the views print some of them.

At run time it is a plain dictionary. A field that is not `NotRequired` is in every row from its
creation (`candidate_rows.candidate_from_repo` and `candidate_rows.empty_candidate`); any other
field is there only after the step named at it has set it. "?" means not checked, or the source
does not say. `json_view.FIELDS` names the fields that are printed."""

from collections.abc import MutableMapping, Sequence
from typing import NotRequired, TypedDict, cast

from builtalready.core.output_types import Evidence, Image, Manager, Match, Package, Unknown


class TextRow(TypedDict):
    """What a search row and a row of the news scan share: enough to measure relevance."""

    # `owner/name` of a GitHub repository; else a package name, host and path, or a title
    name: str
    # all the words that relevance looks at; not printed. Sources add to it
    text: NotRequired[str]
    # first plain text of the README (`enrich.read_readmes`); untrusted, only for relevance
    readme_intro: NotRequired[str]


class CatalogValues(TypedDict):
    """The measures that a local catalog froze. They only count if no live ones come."""

    stars: int
    last_push: str  # "2026-12-17" or "?"
    license: str  # SPDX id, "NOASSERTION" or "none"
    archived: bool


class Candidate(TextRow):
    """A row of a search result."""

    # --- from the source that found it ---

    # the page of the tool; empty if no checked address is known
    url: str
    # the sources that found the row, such as "hn (12 points)" or "extra channel: fresh"
    sources: list[str]
    # the source's own short description; "?" if it has none
    description: NotRequired[str]
    topics: NotRequired[list[str]]  # GitHub topics
    language: NotRequired[str]  # main language; empty if unknown
    homepage: NotRequired[str]  # the repository's homepage field (GitHub); "?" if none
    created: NotRequired[str]  # day the repository was created (GitHub), "?" if unknown
    # summed reciprocal rank fusion share of the source rankings (`ranking.rrf`)
    rrf: NotRequired[float]
    # a GitHub search variant matched in the README, so the README is worth reading
    readme: NotRequired[bool]
    hn: NotRequired[str]  # Hacker News points, "12 points"
    # recipe lists that describe the tool: "awesome", "tldr", "debian" (`needs`)
    recipes: NotRequired[list[str]]
    in_catalog: NotRequired[bool]  # hub index: the repository is in the main catalog
    # waiting stale measures of a catalog row; removed once used (`catalog.fill_from_catalog`)
    catalog: NotRequired[CatalogValues]
    extra_channel: NotRequired[bool]  # came through a channel of small and new tools (`slots`)
    old_name: NotRequired[str]  # name before a rename, lower case (`live_check`)

    # --- measures from GitHub ---

    stars: int | Unknown
    last_push: str  # "2026-12-17" or "?"
    license: str  # SPDX id, "NOASSERTION", "none" or "?"; a package record may replace it
    open_issues: int | Unknown  # open issues plus open pull requests
    owner: str  # "organization", "person" or "?", with " · archived" if so
    archived: NotRequired[bool]
    # the later of the package's and GitHub's latest release, or "?" (`releases`)
    last_release: str
    # GitHub's latest release alone, or "?", so that a package date can still be replaced
    github_release: NotRequired[str]
    # stars, last push and license may be the stale values of the catalog, not live ones
    # (`catalog.fill_from_catalog`)
    catalog_stale: NotRequired[bool]

    # --- use (ecosyste.ms, package registries, deps.dev, hub index) ---

    scorecard: str  # OpenSSF Scorecard score, "none" (no record) or "?" (`deps_dev`)
    # package ecosystem of the row, or of its most downloaded package
    ecosystem: NotRequired[Manager]
    # of a month; None: the registry gives none
    monthly_downloads: NotRequired[int | None]
    # crates.io counts in total, not per month: a sign of use, but never compared with a monthly
    # count (`use_order`, `usage_level`)
    total_downloads: NotRequired[int | None]
    dependents: NotRequired[int | None]  # repositories that depend on the package
    usage_unread: NotRequired[bool]  # internal: the package facts could not be read (`ecosystems`)
    # (name, latest version) of the most downloaded package (`ecosyste.ms`)
    package: NotRequired[Sequence[str | None]]
    top_packages: NotRequired[list[str]]  # internal: its most used packages, the first is `package`
    # internal: the package of the downloads, if not `package`; with its registry if that differs
    downloads_of: NotRequired[str]
    # internal: excluded thing → "needed" or "optional" by its README (`selection.exclusions`)
    readme_exclusions: NotRequired[dict[str, str]]
    job_gap: NotRequired[str]  # internal: a word of the job that the judge did not find
    asked_package: NotRequired[str]  # internal: the package name that `check` was given
    copy_warning: NotRequired[bool]  # internal: its README speaks of copies (`install.denials`)
    given_up: NotRequired[bool]  # internal: the top of the README says so (`texts.given_up`)
    readme_license: NotRequired[str]  # internal: the license the README names, if GitHub sees none
    # internal: names of what its own package installs with it (`check` only); extras do not count
    runtimes: NotRequired[dict[str, str]]  # internal: oldest runtime its manifests ask for
    runtime_dependencies: NotRequired[list[str]]
    in_maintenance: NotRequired[bool]  # internal: the top of its README says so
    only_package: NotRequired[bool]  # internal: a registry row without a GitHub repository
    readme_line: NotRequired[str]  # internal: the README line that names the thing in the need
    main_package: NotRequired[str]  # internal: the one that the README calls the preferred one
    unsaid: NotRequired[list[str]]  # internal: words of the need that only the others' texts have
    not_named: NotRequired[list[str]]  # internal: words of the need that its texts do not have
    continued_at: NotRequired[str]  # internal: the repository that its package names today
    windows_said: NotRequired[list[str]]  # internal: winget and Scoop commands of its README
    windows_command: NotRequired[str]  # internal: the one that the list of winget or Scoop proves
    new_home: NotRequired[str]  # internal: the README says that the project moved there
    ways_without: NotRequired[dict[str, str]]  # internal: platform -> README heading ("Non-Docker")
    maturity: NotRequired[str]  # internal: "alpha", as the README says of itself
    own_code: NotRequired[list[str]]  # internal: conditions that need code of your own
    newer_version: NotRequired[str]  # internal: named by a deprecated newest release
    odd_license: NotRequired[bool]  # internal: the license file excludes somebody or some use
    is_dual: NotRequired[bool]  # internal: its README lets you choose the license
    is_sold: NotRequired[bool]  # internal: its README asks for a license key
    no_commerce: NotRequired[bool]  # internal: its README forbids commercial use of a part
    weights_license: NotRequired[bool]  # internal: its README names a license of model weights
    package_license: NotRequired[str]  # license of that package, for display only
    awesome: NotRequired[int]  # number of awesome list sections that name it
    listed_in: NotRequired[int]  # number of independent lists in the hub index
    # Homebrew formula or cask, such as "brew formula", and its installs in 30 days (None: the
    # number belongs to another formula)
    packaged_in: NotRequired[list[str]]
    brew_installs: NotRequired[int | None]

    # --- how to install (`package_names`, `container_images`) ---

    packages: NotRequired[list[Package]]
    images: NotRequired[list[Image]]
    images_checked: NotRequired[bool]  # internal: an earlier step finished the image checks
    advisories: NotRequired[list[str]]  # ids of known vulnerabilities of the latest version
    advisories_of: NotRequired[str]  # internal: that version, "npm name 1.0.0"
    # what a registry says of it: retired on Hex, discontinued on pub.dev, deprecated in Homebrew,
    # unmaintained in RustSec, withdrawn (deprecated by its authors, on npm)
    package_status: NotRequired[str]

    # --- the check against the need (relevance check, judge) ---

    match: NotRequired[Match]  # answer of the short relevance check
    judge: NotRequired[str]  # "label: the judge's reason", as printed (`verdict.judge_all`)
    evidence: NotRequired[list[Evidence]]  # the quote behind each decided condition
    disputed: NotRequired[list[int]]  # numbers of conditions the judge disputes without proof
    full_readme: NotRequired[bool]  # the second look read the full README
    # what the judge reads: README text, documentation, extra evidence; untrusted, not printed
    judge_readme: NotRequired[str]
    readme_max: NotRequired[int]  # a longer limit for `judge_readme` on the second look
    docs: NotRequired[str]
    extra_evidence: NotRequired[str]

    # --- marks added at the end (`own_registry_match.mark`) ---

    quality_notes: NotRequired[str]  # notes joined with ", "
    in_registry: NotRequired[str]  # status in your registry, or empty
    moved_to: NotRequired[str]  # new `owner/name` of a row with stale catalog data
    fork_of: NotRequired[str]  # `owner/name` of the repository it was forked from
    home: NotRequired[str]  # the forge an archived or mirror repository names as its home


class NewsRepository(TextRow):
    """A repository in the weekly news scan (`news.rules.candidate`), read from GitHub only."""

    url: str
    description: str  # empty if none
    topics: list[str]
    stars: int
    last_push: str  # "2026-12-17", empty if unknown
    created: str  # as `last_push`
    license: str  # SPDX id or "none"
    language: str  # empty if unknown
    archived: bool
    fork: bool
    version: int  # number of releases
    fork_count: int


class NewsCandidate(NewsRepository):
    """A measured repository together with the feeds that named it (`news.scan`)."""

    sources: list[str]
    score: NotRequired[float]  # set by `news.rules.rank_all`


def by_name(candidate: Candidate) -> MutableMapping[str, object]:
    """Return the same row as a mapping, for code that picks a field by a name that is only known
    at run time. Writes through it are not type-checked."""
    return cast("MutableMapping[str, object]", candidate)
