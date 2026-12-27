"""Does a README warn against the package that it names? (pure)

"Do not use `pip install widget`, it copies us" names a package too, and whoever published the copy
points it back at the repository. So a name in such a sentence is no statement of the project
(`is_denied`). No list of phrases knows every wording, so a README that speaks of copies at all
(`warns_of_copies`) proves no package alone: then only a manifest or a signed origin does."""

import re

# the word stands right before the command: "if you do not use uv, run `pip install tool`" is none
REFUSED = re.compile(
    r"(?:~~|\b(?:do|does|should|must)\s+not|n['\u2019]t|\bnever|\bavoid|\binstead\s+of|\brather\s+than|\bnot)"
    r"(?:\s+(?:to|ever|use|using|install|installing|run|running|do|try|the|package|command))*[\s`*_\"'(\[:$]*$",
    re.IGNORECASE,
)
FOREIGN = re.compile(
    r"\b(?:not\s+(?:ours|our\s+(?:package|project)|affiliated|related|maintained\s+by\s+us|published\s+by\s+us"
    r"|the\s+(?:official|same|real|right|correct))|(?:un|not\s+)official|unrelated|malware|malicious|impostor"
    r"|imposter|impersonat\w*|typo-?squat\w*|squatt\w*|counterfeit|fake|scam|hijacked|copycat"
    r"|(?:different|another|other|someone\s+else['\u2019]?s?)\s+(?:project|package|author))\b",
    re.IGNORECASE,
)
REGISTRY = r"(?:pypi|npm|crates\.io|rubygems|nuget|packagist|maven(?:\s+central)?|hex|pub\.dev)"
COPIES = re.compile(
    r"\b(?:(?:is|are)(?:\s+not|n['\u2019]t)\s+(?:ours\b|our\s+(?:package|project)\b"
    rf"|(?:yet\s+)?(?:(?:published|available|released)\s+)?(?:on|to|in)\s+(?:the\s+)?{REGISTRY})"
    r"|(?:fake|malicious|counterfeit|copycat|unofficial|impostor|imposter)\s+(?:\w+\s+)?(?:packages?|cop(?:y|ies))"
    r"|stranger['\u2019]?s?\s+(?:copy|package)|typo-?squat\w*|impersonat\w*"
    rf"|(?:package|name|project)\s+(?:called\s+\S+\s+)?on\s+{REGISTRY}\s+(?:is|belongs)\s+(?:not|to\s+some|unrelated|a\s+different|another)"
    r"|not\s+affiliated\s+with\s+(?:this|the\s+\S+)\s+(?:package|project))",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"[.!?][)*_\"'`]*(?=\s)|\n\s*(?:\n|[-*+#|>]|\d+\.|```|~~~)")
SPAN = 400  # characters of a sentence on each side
FENCE = re.compile(r"\s*(?:```|~~~)[^\n]*\n?")


def warns_of_copies(readme: str) -> bool:
    """Tell whether the README says that a package of this name is somebody else's, or that it is
    not published in a registry."""
    return COPIES.search(readme) is not None


def is_denied(readme: str, start: int, end: int) -> bool:
    """Tell whether the sentence around `readme[start:end]` refuses what stands there or calls it
    somebody else's. A line in a code block belongs to a sentence before it that ends with a
    colon ("This package is not ours:")."""
    before = _before(readme, start)
    after = readme[end : end + SPAN]
    if stop := SENTENCE_END.search(after):
        after = after[: stop.start()]
    return bool(REFUSED.search(before) or FOREIGN.search(before) or FOREIGN.search(after))


def _before(readme: str, start: int) -> str:
    """The sentence up to `start`, with the one that introduces its code block."""
    text = readme[max(0, start - SPAN) : start]
    stops = list(SENTENCE_END.finditer(text))
    if not stops:
        return text
    last = stops[-1]
    before = text[last.end() :]
    if "```" in last[0] or "~~~" in last[0]:
        intro = text[: last.start()].rstrip()
        if intro.endswith(":"):
            earlier = list(SENTENCE_END.finditer(intro))
            return (intro[earlier[-1].end() :] if earlier else intro) + "\n"
        return FENCE.sub("", before)
    return before
