"""The types of the `--json` output (pure): the nested objects that code builds and the view
that is printed. `data/schemas/output.json` is the published form of the same contract; a test
keeps the two in step (same keys, same required keys, same enumerations). At run time these are
plain dictionaries.

Internally a candidate is still `parsing.Candidate` (`dict[str, Any]`): typing it would touch
about 40 modules at once; the output boundary is typed here first."""

from typing import Any, Literal, NotRequired, TypedDict

Verdict = Literal["use", "verify", "partial", "no-strong-candidate", "inconclusive"]
Label = Literal["fit", "job_proven", "partial", "unknown", "assumption_violated", "eliminated"]
Match = Literal["yes", "part", "no"]
EvidenceState = Literal["met", "violated", "suspect", "conflict"]
EvidenceSource = Literal["readme", "description", "documentation", "homepage or list", "github"]
PackageProof = Literal["manifest", "readme", "homebrew", "attestation"]
ImageProof = Literal["owner"]
StatedIn = Literal["readme", "compose"]
Scope = Literal["user", "project", "variable"]
ConditionKind = Literal["must", "must_not"]
Unknown = Literal["?"]
EVIDENCE_STATES: tuple[EvidenceState, ...] = ("met", "violated", "suspect", "conflict")


class Evidence(TypedDict):
    """What proves or breaks one condition (`proof.of`)."""

    condition: str
    state: EvidenceState
    quote: str
    source: EvidenceSource


class Package(TypedDict):
    """What to install (`sources.package_names`); `confirmed_by` None: nothing confirms it."""

    manager: str
    name: str
    confirmed_by: PackageProof | None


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


class Details(TypedDict):
    """The first judged candidate (`verdict.conclude`, `judge._risk`)."""

    candidate: str
    proven: list[str]
    unknown: list[str]
    violated: list[str]
    verify: list[str]
    exclusions_unknown: list[str]
    full_readme: bool
    risks: NotRequired[list[str]]
    fit_but_neglected: NotRequired[list[str]]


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


class CandidateView(TypedDict):
    """A printed candidate (`json_view.FIELDS`); unknown metrics are `?`."""

    name: str
    url: str
    description: str
    stars: int | Unknown
    last_push: str
    last_release: str
    license: str
    usage: str
    open_issues: int | Unknown
    owner: str
    scorecard: str
    quality_notes: NotRequired[str]
    sources: NotRequired[list[str]]
    in_registry: NotRequired[str]
    recipes: NotRequired[list[str]]
    language: NotRequired[str]
    topics: NotRequired[list[str]]
    archived: NotRequired[bool]
    awesome: NotRequired[int]
    monthly_downloads: NotRequired[int | None]
    dependents: NotRequired[int | None]
    moved_to: NotRequired[str]
    match: NotRequired[Match]
    judge: NotRequired[str]
    evidence: NotRequired[list[Evidence]]
    listed_in: NotRequired[int]
    advisories: NotRequired[list[str]]
    packages: NotRequired[list[Package]]
    images: NotRequired[list[Image]]


class ResultView(TypedDict):
    """The printed result (`json_view.RESULT_FIELDS`)."""

    schema_version: int
    query: str
    candidates: list[CandidateView]
    candidates_total: int
    incomplete: bool
    incomplete_reasons: list[str]
    sources_checked: list[str]
    unavailable: dict[str, str]
    not_applicable: dict[str, str]
    not_found: list[str]
    unverified: NotRequired[list[dict[str, str]]]
    neighbors: list[str]
    registry_matches: list[dict[str, str]]
    model: str
    models: NotRequired[dict[str, Any]]
    searches: NotRequired[dict[str, Any]]
    spec: NotRequired[dict[str, Any]]
    assumptions: NotRequired[list[dict[str, str]]]
    web: NotRequired[dict[str, Any]]
    judge: NotRequired[Judge]
    defaults: NotRequired[Defaults]
