"""The types of the `--json` output (pure): the nested objects that code builds and the view
that is printed. `data/schemas/output.json` is the published form of the same contract; a test
keeps the two in step (same keys, same required keys, same enumerations). At run time these are
plain dictionaries. The row a search works on is `candidate.Candidate`; `json_view` makes the
printed one from it."""

from typing import Literal, NotRequired, TypedDict

Verdict = Literal["use", "verify", "partial", "no-strong-candidate", "inconclusive"]
Label = Literal["fit", "job_proven", "partial", "unknown", "assumption_violated", "eliminated"]
Match = Literal["yes", "part", "no"]
Manager = Literal[
    "npm", "pypi", "cargo", "go", "rubygems", "packagist", "nuget", "maven", "hex", "pub", "brew",
    "brew --cask",
]  # fmt: skip
RegistryStatus = Literal["in_use", "trial", "watch", "rejected"]
Form = Literal["cli", "library", "service", "action", "app", "any"]
Origin = Literal["stated", "assumed"]
AssumptionField = Literal["job", "form", "language", "platform", "must", "must_not", "note"]
EvidenceKind = Literal["job", "must", "must_not"]
EvidenceState = Literal["met", "violated", "suspect", "conflict"]
EvidenceSource = Literal[
    "readme",
    "description",
    "documentation",
    "homepage or list",
    "github",
    "compose file",
    "package registry",
    "its manifest",
]
PackageProof = Literal["manifest", "readme", "established", "homebrew", "attestation"]
ImageProof = Literal["owner"]
StatedIn = Literal["readme", "compose"]
Scope = Literal["user", "project", "variable"]
ConditionKind = Literal["must", "must_not"]
Unknown = Literal["?"]
EVIDENCE_STATES: tuple[EvidenceState, ...] = ("met", "violated", "suspect", "conflict")


class Evidence(TypedDict):
    """What proves or breaks one condition (`proof.of`)."""

    condition: str
    kind: EvidenceKind
    state: EvidenceState
    quote: str
    source: EvidenceSource


class Package(TypedDict):
    """What to install (`package_names`); `confirmed_by` None: nothing confirms it."""

    manager: Manager
    name: str
    confirmed_by: PackageProof | None
    # does the registry hold a signed origin that names the repository? missing for Go, whose module
    # path is the repository, and for Homebrew
    signed: NotRequired[bool]
    first_published: NotRequired[str]  # date of its oldest version
    much_used: NotRequired[bool]  # its own counts, not those of another package of the project
    one_sided: NotRequired[bool]  # the repository names it, its registry page names no repository
    one_of_several: NotRequired[bool]  # maybe one part of the project, not the one you need
    outdated: NotRequired[str]  # its last release, if the project has moved on without it


class Image(TypedDict):
    """The container image to run (`images.decide`)."""

    name: str
    tag: NotRequired[str]
    confirmed_by: ImageProof | None
    stated_in: NotRequired[StatedIn]


class DefaultsFile(TypedDict):
    """A configuration file that was read."""

    scope: Scope
    path: str


class DefaultsCondition(TypedDict):
    """A condition that the files add."""

    kind: ConditionKind
    text: str


class Defaults(TypedDict):
    """The `defaults` field (`defaults.view`)."""

    files: list[DefaultsFile]
    keys: dict[str, Scope]
    conditions: list[DefaultsCondition]
    judged: bool


class Coverage(TypedDict):
    """How many candidates and conditions the judge saw."""

    sources: int
    candidate: int
    pool: int
    judged: int
    conditions: int
    unproven: int
    unproven_names: list[str]
    not_judged: int


class LeadingConditions(TypedDict):
    """How the first judged candidate meets the conditions (`verdict.details`)."""

    candidate: str
    proven: list[str]
    unknown: list[str]
    violated: list[str]
    verify: list[str]
    exclusions_unknown: list[str]
    fit_but_neglected: NotRequired[list[str]]


class Details(LeadingConditions):
    """The first judged candidate (`verdict.conclude`, `judge._risk`)."""

    full_readme: bool
    risks: NotRequired[list[str]]


class Judge(TypedDict):
    """The `judge` field. Without a verdict only `verdict` (None) and `reason` (text) are set."""

    verdict: Verdict | None
    reason: str | list[str]
    incomplete: NotRequired[list[str]]
    counts: NotRequired[dict[Label, int]]
    labels: NotRequired[dict[str, Label]]
    coverage: NotRequired[Coverage]
    details: NotRequired[Details]
    notes: NotRequired[list[str]]
    adapter: NotRequired[str]
    over_budget: NotRequired[int]
    fit_with_open_exclusion: NotRequired[int]
    fit_unfinished: NotRequired[int]
    fit_with_open_assumption: NotRequired[int]
    all_proven: NotRequired[list[str]]
    ruled_out: NotRequired[list[str]]


class CandidateView(TypedDict):
    """A printed candidate (`json_view.FIELDS`); unknown metrics are `?`."""

    name: str
    url: NotRequired[str]
    description: str
    stars: int | Unknown
    last_push: str | Unknown
    last_release: str | Unknown
    license: str
    usage: str
    open_issues: int | Unknown
    owner: str
    scorecard: str
    warnings: NotRequired[list[str]]
    quality_notes: NotRequired[str]
    sources: NotRequired[list[str]]
    in_registry: NotRequired[str]
    recipes: NotRequired[list[str]]
    language: NotRequired[str]
    topics: NotRequired[list[str]]
    archived: NotRequired[bool]
    created: NotRequired[str | Unknown]
    awesome: NotRequired[int]
    monthly_downloads: NotRequired[int | None]
    dependents: NotRequired[int | None]
    moved_to: NotRequired[str]
    fork_of: NotRequired[str]
    home: NotRequired[str]
    match: NotRequired[Match]
    judge: NotRequired[str]
    evidence: NotRequired[list[Evidence]]
    listed_in: NotRequired[int]
    advisories: NotRequired[list[str]]
    packages: NotRequired[list[Package]]
    images: NotRequired[list[Image]]


class Unverified(TypedDict):
    """A name that could not be checked: an extra-channel candidate, or a name the model gave
    that no candidate stands for (`url` empty when there is no checked address)."""

    name: str
    url: str


class RegistryMatch(TypedDict):
    """A match in your own registry (`own_registry_match`)."""

    status: RegistryStatus
    name: str
    url: str
    note: str
    scope: NotRequired[Literal["user", "project"]]  # written by `json_view`


class Models(TypedDict):
    """The family that answered each model step (`routing.record`)."""

    suggestion: NotRequired[str]
    relevance: NotRequired[str]
    web: NotRequired[str]
    judge: NotRequired[str]
    failed: NotRequired[dict[str, str]]


class Searches(TypedDict):
    """GitHub searches (`pipeline._note_incompleteness`); `used` and `skipped` only with `--all`."""

    summary: str
    used: NotRequired[list[str]]
    skipped: NotRequired[list[str]]


class SpecCondition(TypedDict):
    """A condition of the spec."""

    text: str
    origin: Origin


class Choice(TypedDict):
    """A value of the spec and whether the need stated it."""

    value: str
    origin: Origin


class FormChoice(TypedDict):
    """The form of the tool."""

    value: Form
    origin: Origin


class Spec(TypedDict):
    """The spec of the need (`need_spec.write`)."""

    job: str
    form: FormChoice
    language: Choice
    platform: Choice
    must: list[SpecCondition]
    must_not: list[SpecCondition]
    anchors: list[str]
    queries: list[str]
    names: list[str]


class Assumption(TypedDict):
    """What the model assumed."""

    field: AssumptionField
    text: str


class WebCandidate(TypedDict):
    """A tool that the web search named. Its measures are in its row of `candidates`, not here."""

    name: str
    urls: list[str]
    reason: str
    flag: list[str]


class Web(TypedDict):
    """The web search (`web_search.add_web_candidates`); `candidates` only with `--all`."""

    family: str | None
    note: str
    incomplete: bool
    candidates: NotRequired[list[WebCandidate]]


class Start(TypedDict):
    """The tool to look at first (`view.brief`)."""

    name: str
    url: str
    install: NotRequired[str]  # the command, only for a package that is proven to be its own
    why: list[str]
    check: list[str]
    otherwise: list[str]  # the next tools


class ResultView(TypedDict):
    """The printed result (`json_view.RESULT_FIELDS`)."""

    schema_version: Literal[2]
    query: str
    incomplete: bool
    incomplete_reasons: list[str]
    conditions_checked: NotRequired[bool]
    hints: NotRequired[list[str]]
    notice: NotRequired[str]  # always there since 0.25.0
    start_here: NotRequired[Start]
    candidates_total: int
    candidates: list[CandidateView]
    sources_checked: list[str]
    unavailable: dict[str, str]
    not_applicable: dict[str, str]
    not_found: list[str]
    unverified: NotRequired[list[Unverified]]
    neighbors: list[str]
    registry_matches: list[RegistryMatch]
    model: str
    models: NotRequired[Models]
    searches: NotRequired[Searches]
    spec: NotRequired[Spec]
    assumptions: NotRequired[list[Assumption]]
    web: NotRequired[Web]
    judge: NotRequired[Judge]
    defaults: NotRequired[Defaults]
