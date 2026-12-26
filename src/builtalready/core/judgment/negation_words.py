"""The words that deny, split or qualify a statement (pure; used by `clauses` and `negation`).

The lists are closed on purpose: a new word is added here. The Turkish words are on purpose too:
READMEs and quotes can be Turkish."""

PLANNED, GONE = "planned", "disabled"
UNCLEAR, HAS_NO, WITHOUT = "\x01", "\x02", "\x03"  # no word of a text
# The Turkish words in these negation lists are on purpose: READMEs and quotes can be Turkish.
NEGATED = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "cannot", "olmadan", "gerektirmez", "desteklemez", "içermez",
                     HAS_NO})  # fmt: skip
PREDICATE_NEGATED = frozenset({"not", "never", "cannot", "değil", "yok", "olmadan", "gerektirmez",
                            "desteklemez", "içermez"})  # fmt: skip  # these come AFTER the word
DENIED = frozenset({"deprecated",
                    "unsupported", "unavailable", "missing", "dropped", "removed", "discontinued",
                    "lacks", "lack", "lacking", "unable", "impossible", "unimplemented",
                    "absent"})  # fmt: skip
WEAK = DENIED | {
    PLANNED,
    "roadmap",
    "todo",
    "wip",
    "upcoming",
    "future",
    "someday",
    "abandoned",
    "excluded",
    UNCLEAR,
    WITHOUT,
}
AFTER = PREDICATE_NEGATED | WEAK
# what follows one of these words is another statement
SPLITTING = frozenset({"and", "but", "or", "so", "if", "when", "because", "while", "unless", "as",
                       "where", "since", "until", "although", "though", "ve", "ama"})  # fmt: skip
JOINING = SPLITTING | {"that", "which", "who", "you", "we", "it", "they"}
LINKING = frozenset({"is", "are", "was", "were", "has", "have", "will"})
INSERTED = LINKING | PREDICATE_NEGATED | {"does", "do", "can"}  # after "(experimental)"
NO_LIST = LINKING | JOINING | NEGATED | {"does", "do"}
# "cookie-free", "cookie free": these negate the word before them
TRAILING_NEGATED = frozenset({"free", "less"})
# after "X is not" these say that X is absent; another word ("not anonymous") leaves it open
ABSENCE = frozenset({"required", "needed", "necessary", "mandatory", "available", "supported",
                     "used", "included", "sent", "collected", "enabled", "installed", "implemented",
                     "possible", "present", "there", "tracked", "stored", "shared", "involved",
                     "part", "allowed", "yet", "need", "require", "requirement", "dependency",
                     "planned", "work", "exist"})  # fmt: skip
LACKING = ABSENCE | {"support", "supports", "supporting", "run", "runs", "running", "works",
                     "working", "function", "functional", "operate", "offer", "offered", "offers",
                     "provide", "provided", "provides", "include", "includes", "have", "contain",
                     "ship", "shipped", "ready", "added", "finished", "complete", "done",
                     "compatible", "covered", "maintained", "tested", "handle", "handled", "use",
                     "allow", "let", "enable", "intended", "designed", "meant", "able", "attempt",
                     "try", "aim", "plan", "written", "built", "made", "based", "in"}  # fmt: skip
PASSING = frozenset({"a", "an", "be", "been", "being", "at", "all", "currently", "ever", "even",
                     "strictly", "officially", "really", "longer"})  # fmt: skip
