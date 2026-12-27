"""Does a README warn against the package that it names? (pure)

"Do not use `pip install widget`, it copies us" names a package too, and whoever published the copy
points it back at the repository. So a name in such a sentence is no statement of the project
(`is_denied`). No list of phrases knows every wording, so a README that speaks of copies anywhere
(`warns_of_copies`) leaves only a signed origin as proof: the manifest names the package too, and a
copy needs no more than a name that is free."""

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
# how a sentence names a registry
REGISTRIES = {
    "pypi": r"pypi|pip\s+(?:install|package)|python\s+package\s+index",
    "npm": r"npm(?:js)?",
    "cargo": r"crates\.io|cargo",
    "rubygems": r"rubygems|gem\s+install",
    "nuget": r"nuget",
    "packagist": r"packagist",
    "maven": r"maven(?:\s+central)?",
    "hex": r"hex\.pm",
    "pub": r"pub\.dev",
}
ANY_REGISTRY = rf"\b(?:{'|'.join(REGISTRIES.values())})\b"
# somebody else's package; "an unofficial client" and "not affiliated with X" speak of the project
STRANGE = re.compile(
    r"(?:\b|(?=n['\u2019]t))(?:(?:not|n['\u2019]t)\s+(?:ours\b|our\s+(?:package|project)\b"
    r"|(?:\w+\s+)?(?:maintained|published|owned|made|created|built|run|uploaded|released|controlled)\s+by\s+(?:us|me|the\s+(?:authors?|maintainers?))\b"
    r"|by\s+(?:us|me|the\s+(?:authors?|maintainers?))\b"
    r"|related\s+to\s+(?:us|this\s+(?:project|repo\w*))\b)|nothing\s+to\s+do\s+with\s+(?:us|this\s+(?:project|repo\w*))\b"
    r"|(?:not|n['\u2019]t)\s+(?:own|control)\s+(?:the|this|that)\s+(?:\w+\s+)?(?:name|package)\b"
    r"|(?:taken|registered|claimed|published|grabbed|owned)\s+by\s+(?:an?\s+attacker|someone\s+else|somebody\s+else|an?\s+stranger|a\s+third\s+party)\b"
    r"|(?:no\s+(?:connection|relation)|not\s+(?:connected|affiliated|associated))\s+(?:to|with)\s+(?:us|this)\b"
    r"|(?:is|are)\s+not\s+from\s+(?:us|this)\b|beware\s+of\s+(?:the|a|any)\b|steals?\s+your\b"
    r"|squatt(?:ed|er|ers)\b|counterfeit\b|copycats?\b|scam\b|fake\s+(?:\w+\s+)?(?:packages?|cop(?:y|ies))\b"
    # a security tool speaks of these too
    r"|(?:beware\b|careful\b|caution:|warning:|attention:).{0,80}?\b(?:malicious|typo-?squat|impersonat|impost[eo]r)\w*"
    r"|stranger['\u2019]?s?\s+(?:copy|package)\b"
    r"|no\s+(?:control|influence)\s+over\b"
    r"|(?:not|n['\u2019]t)\s+(?:come|came)\s+from\s+us\b|is\s+an?\s+(?:trojan|malicious|fake)\b"
    rf"|(?:not|n['\u2019]t)\s+own\s+\S+\s+on\s+{ANY_REGISTRY}"
    r"|(?:is|are)\s+not\s+this\s+(?:project|package|repo\w*|tool|library)\b|\ban\s+unrelated\s+package\b"
    r"|\bthis\s+package\s+(?:was|is|has\s+been)\s+(?:hijacked|compromised|stolen)\b|is\s+something\s+else\b"
    r"|is\s+(?:unrelated|malware|malicious|fake|(?:a\s+)?hijacked|someone\s+else['\u2019]?s|somebody\s+else['\u2019]?s"
    r"|an?\s+(?:different|unrelated)\s+(?:project|package|tool|library|program|thing|one))\b"
    r"|no\s+longer\s+(?:ours\b|our\s+(?:package|project)\b)"
    r"|\b(?:fork|copy|package|one)\s+(?:made\s+)?(?:by|of|from)\s+some(?:one|body)\s+else\b"
    r"|\b(?:installs?|(?:gets?|gives?)\s+you)\s+(?:something\s+else|an?\s+(?:different|unrelated|other))\b"
    r"|belongs?\s+to\s+(?:some(?:one|body)\s+else|an?(?:other)?\s+(?:different\s+|unrelated\s+)?(?:project|person|author)))",
    re.IGNORECASE,
)
# "not on PyPI yet", "we do not publish to npm", "there is no official PyPI package"
UNPUBLISHED = re.compile(
    # "do not install widget from PyPI"; "do not install from PyPI with sudo" is none
    rf"\b(?:do\s+not|don['\u2019]t|never)\s+(?:use|install)\s+(?!it\b|from\b)\S+\s+from\s+(?:the\s+)?{ANY_REGISTRY}"
    r"|\b(?:do\s+not|don['\u2019]t|never)\s+install\s+(?!it\b|with\b)\S+\s+(?:with|using|via|through)\s+(?:pip|npm|cargo|gem)\b"
    rf"|\b(?:ignore|avoid)\s+(?:the\s+)?(?:\S+\s+)?package\s+on\s+{ANY_REGISTRY}"
    rf"|\b(?:(?:not|n['\u2019]t|never)\s+(?:trust|use|install)|avoid|ignore)\s+the\s+{ANY_REGISTRY}\s+(?:version|package|one)\b"
    rf"|{ANY_REGISTRY}['\u2019]s\s+\S+\s+is\s+(?:not|an?\s+(?:different|unrelated))\b"
    # "The package on PyPI is not official"
    rf"|\bpackage\s+(?:\S+\s+)?on\s+(?:the\s+)?{ANY_REGISTRY}\s+(?:is\s+not|isn['\u2019]t)\s+(?:an?\s+|the\s+)?official"
    rf"|{ANY_REGISTRY}\s+package\s+(?:is\s+not|isn['\u2019]t)\s+(?:an?\s+|the\s+)?official"
    # "we have not uploaded this"; "these artifacts cannot be uploaded" speaks of some files
    rf"|\b(?:we|i)\s+(?:have\s+|did\s+|do\s+)?(?:not|never)\s+upload(?:ed)?\s[^.]{{0,40}}{ANY_REGISTRY}"
    # "we did not publish the PyPI package"
    rf"|\b(?:not|n['\u2019]t|never)\s+publish(?:ed)?\s+(?:the|this|that|any)\s+{ANY_REGISTRY}\s+package"
    rf"|(?:\b(?:not|never|no\s+longer|cannot\s+be)|n['\u2019]t)\s+(?:(?:yet|currently|be|been|officially|be\s+found|any\s+\w+)\s+)*"
    rf"(?:(?:publish\w*|availab\w*|releas\w*|distribut\w*|host\w*)\s+(?:\w+\s+){{0,3}})?(?:on|to|in|via|through)\s+(?:the\s+)?{ANY_REGISTRY}(?!\s+as\b)"
    rf"|\bno\s+(?:official\s+)?{ANY_REGISTRY}\s+(?:package|release)|\bno\s+(?:official\s+)?(?:package|release)\s+(?:yet\s+)?on\s+{ANY_REGISTRY}",
    re.IGNORECASE,
)
# next to the name of a registry these words leave no doubt; "an unofficial client" is not one
HELD = re.compile(
    # "contains malware", "steals credentials"; a scanner "finds malware on PyPI"
    r"\b(?:(?:contains?|is|has|ships?)\s+(?:\w+\s+)?(?:malware|bogus|rogue|dangerous)|steals?\s+\S+"
    r"|look-?alikes?|knock-?offs?|(?:not|n['\u2019]t)\s+legit(?:imate)?"
    r"|impost[eo]rs?|impersonat\w*|counterfeit|squat\w*|some(?:one|body)\s+(?:else|registered|grabbed|took|published|uploaded)"
    r"|another\s+(?:person|author|developer|company)|unauthori[sz]ed|phishing|without\s+our\s+(?:permission|consent)"
    r"|\bsome(?:one|body)\s+(?:that\s+|whom?\s+)?(?:we|i)\s+(?:do\s+not|don['\u2019]t)\s+know\b"
    r"|\bno\s+(?:link|ties?|association)\s+(?:with|to)\b|\bre-?upload(?:ed)?\b"
    r"|(?:owned|held|published|run|maintained)\s+by\s+an?\s*(?:other|different|unrelated)\b"
    r"|(?:not|n['\u2019]t)\s+(?:from|by)\s+(?:the|its)\s+(?:original\s+|real\s+)?(?:authors?|maintainers?|developers?)\b"
    r"|(?:never|not)\s+registered\b|belongs?\s+to\s+(?:an?\s+)?(?:different|another|other|unrelated)\b"
    r"|scammers?|(?:not|n['\u2019]t)\s+the\s+owners?\s+of|without\s+(?:us|our)\s+(?:knowing|knowledge)"
    r"|strangers?|(?:do\s+not|don['\u2019]t|does\s+not|doesn['\u2019]t)\s+have\s+an?(?:y)?\b"
    # "has been hijacked", "was compromised": a tool that looks for such packages says it otherwise
    r"|(?:has\s+been|have\s+been|was|were|got)\s+(?:hijacked|compromised|taken\s+over|stolen)\b"
    r"|(?:run|owned|held|controlled|maintained|published)\s+by\s+(?:an?\s+)?third\s+part(?:y|ies)\b"
    r"|(?:grabbed|registered|claimed|taken)\s+by\b|is\s+a\s+clone\b|(?:is|are)\s+not\s+(?:us|me|mine)\b"
    r"|no\s+(?:connection|relation|affiliation)\s+(?:with|to)\b"
    r"|nicht\s+von\s+uns\b|geh\u00f6rt\s+nicht\s+(?:zu\s+)?uns\b|n['\u2019]est\s+pas\s+(?:de\s+nous|le\s+n\u00f4tre)\b"
    r"|no\s+es\s+(?:nuestro|oficial)\b|bize\s+ait\s+de\u011fil\b|bizim\s+de\u011fil\b"
    # "the name was already taken", "refers to a different library"
    r"|names?\s+(?:\S+\s+)?(?:is|was|has\s+been)\s+(?:already\s+|unfortunately\s+)?(?:taken|occupied|reserved|in\s+use)\b"
    r"|refers?\s+to\s+(?:an?|some)\s*(?:other|different|unrelated)\b"
    r"|\b(?:not|n['\u2019]t)\s+affiliated\s+with\s+the\s+(?:\S+\s+)?(?:package|project|one)\b"
    r"|(?:lost|no\s+longer\s+have)\s+(?:access|control)\b"
    r"|(?:has|have)\s+no\s+(?:official\s+)?(?:package|release)\b|nothing\s+to\s+do\s+with)",
    re.IGNORECASE,
)
PLACE = re.compile(  # the registry as a place, not `npm install` or `cargo build`
    r"\b(?:not\s+(?:pip|npm)\s+install\b|pip\s+package|pypi|npmjs\S*|on\s+npm|npm\s+package|crates\.io|rubygems|nuget|packagist|hex\.pm|pub\.dev)\b",
    re.IGNORECASE,
)
PACKAGE = re.compile(rf"\bpackages?\b|\bcop(?:y|ies)\b|{ANY_REGISTRY}", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?][)*_\"'`]*(?=\s)|\n\s*(?:\n|[-*+#|>]|\d+\.|```|~~~)")
# "adapted from github.com/a/b (not on npm)" speaks of the other project
OTHER_PROJECT = re.compile(
    r"\b(?:adapted|taken|borrowed|copied|forked|ported|derived|based|inspired)\s[^.]{0,200}github\.com/"
    # "First install Detectron2 separately as it is not distributed via PyPI"
    r"|\binstall\s+\S+\s+(?:separately|yourself|manually|first)\b",
    re.IGNORECASE,
)
# `npm run test:edge` starts a script and names no package; "9.0.0-beta.0 is not on npm yet"
# speaks of one version
SCRIPT = re.compile(r"\bnpm\s+(?:run|test|start|ci)\b\S*", re.IGNORECASE)
VERSION = re.compile(r"\b\d+\.\d+\.\d+\b")
SPAN = 400  # characters of a sentence on each side
FENCE = re.compile(r"\s*(?:```|~~~)[^\n]*\n?")


def warns_of_copies(readme: str, manager: str) -> bool:
    """Tell whether the README says that a package in the registry of `manager` is somebody else's
    or that the project has none there. A sentence that names no registry speaks of all."""
    return any(
        re.search(rf"\b(?:{REGISTRIES.get(manager, manager)})\b", said, re.IGNORECASE)
        or not re.search(ANY_REGISTRY, said, re.IGNORECASE)
        for said in _warnings(readme)
    )


def _warnings(readme: str) -> list[str]:
    """The sentences that speak of a stranger's package or of none, each with the sentence before
    it if it names no package itself ("There is a package on PyPI. It is not ours.")."""
    found, before = [], ""
    for sentence in SENTENCE_END.split(SCRIPT.sub(" ", readme)):
        speaks_of_other = OTHER_PROJECT.search(sentence) or VERSION.search(sentence)
        is_held = HELD.search(sentence) and PLACE.search(sentence)
        if (UNPUBLISHED.search(sentence) or is_held) and not speaks_of_other:
            found.append(sentence)
        elif STRANGE.search(sentence):
            said = sentence if PACKAGE.search(sentence) else f"{before} {sentence}"
            if PACKAGE.search(said):
                found.append(said)
        before = sentence or before
    return found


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
