"""Is an excluded thing optional (pure)? "Must not require Redis" asks whether Redis is needed, not
whether it is named. A README hardly ever says "no Redis needed", but it says "comes with a built-in
memory store", "SQLite (default)" or "Redis is optional"."""

import re

from builtalready.core.need import query_conditions

STORES = frozenset({
    "redis", "valkey", "memcached", "postgres", "postgresql", "mysql", "mariadb", "mongodb",
    "mongo", "elasticsearch", "opensearch", "clickhouse", "cassandra", "kafka", "rabbitmq",
    "nats", "sqs", "firebase", "firestore", "supabase", "dynamodb", "couchdb",
})  # fmt: skip
PLATFORMS = frozenset({
    "docker", "kubernetes", "node", "node.js", "nodejs", "python", "java", "jvm", "php", "ruby",
    "go", "rust", "internet", "browser", "gpu", "cuda", "linux", "windows", "macos",
})  # fmt: skip
_OWN = r"(?:built[- ]?in|embedded|in[- ]?(?:memory|process)|default)"
_STORE = r"(?:store|storage|database|db|backend|queue|broker|cache|memory|sqlite|file\s?system)"
OWN_STORE = re.compile(
    rf"\b{_OWN}\b(?:\W+\w+){{0,3}}?\W+{_STORE}\b"
    rf"|\bsqlite\b\W+(?:\w+\W+){{0,3}}?(?:default|embedded|built[- ]?in)\b"
    r"|\b(?:default|defaults)\W+(?:\w+\W+){0,3}?sqlite\b"
    # a list of backends that ends with memory, or memory as the fallback (slowapi)
    r"|\bmemory\s+(?:backends?|stores?|storages?|limiters?|as\s+a\s+fallback)\b",
    re.IGNORECASE,
)
_WAY = (
    r"(?:(?:run\w*|install\w*|setup|set\s+up|us(?:e|ing|age)|deploy\w*|build\w*|start\w*|manual\w*"
    r"|it|the|app|server|locally|from|source|quick)\W+)*"
)
# headings such as "Installing as binary" (Gatus) or "Bare metal"
NATIVE = re.compile(
    r"\s{0,3}#{1,6}\s[^\w]*((?:(?:run\w*|install\w*|deploy\w*|using)\s+)?"
    r"(?:(?:as|from|with|on|via|the)\s+)*(?:an?\s+)?"
    r"(?:(?:standalone|native|prebuilt|pre-built|static|single)\s+)?"
    r"(?:binar(?:y|ies)|bare[- ]metal))\W*$",
    re.IGNORECASE,
)
SOURCE = re.compile(
    r"\s{0,3}(#{1,6})\s[^\w]*((?:run\w*|install\w*|deploy\w*|build\w*|set\w*\s?up)\s+"
    r"(?:(?:it|the|app|server|and|run|install)\s+)*from\s+(?:the\s+)?source(?:\s+code)?)\W*$",
    re.IGNORECASE,
)
NO_DEPENDENCIES = re.compile(
    r"\b(?:zero|no|without(?:\s+any)?)[\s-]+"
    r"(?:(?:external|runtime|third[- ]party|other)\s+)?dependenc(?:y|ies)\b",
    re.IGNORECASE,
)
# "requires Redis, an in-memory store", "Redis is the default store"
NEEDED = re.compile(r"\b(?:requir\w*|needs?|must|depends?|is)\b", re.IGNORECASE)
DENIAL = re.compile(r"\b(?:no|not|without|lacks?|instead\s+of)\b|n['\u2019]t\b", re.IGNORECASE)


def is_optional(condition: str, quote: str) -> bool:
    """Does the quote show that what the condition excludes ("requires Redis") is not needed? Only
    for one named thing; a store of its own replaces other stores, no dependencies replace any
    library, and "optional" next to the name speaks for itself."""
    names = query_conditions.excluded_names([condition])
    if len(names) != 1:
        return False
    name = next(iter(names))
    if _is_called_optional(name, quote):
        return True
    if name in STORES and (own := OWN_STORE.search(quote)):
        is_named = _has(name, own[0]) or (_has(name, quote) and NEEDED.search(quote) is not None)
        return not is_named and not DENIAL.search(quote)
    return name not in STORES | PLATFORMS and NO_DEPENDENCIES.search(quote) is not None


def ways_without(readme: str) -> dict[str, str]:
    """`heading_without` for every platform that has such a heading."""
    found = {name: heading_without(name, readme) for name in PLATFORMS}
    return {name: heading for name, heading in found.items() if heading}


def heading_without(name: str, readme: str) -> str:
    """The README's heading for a way without the thing: "Non-Docker" (Uptime Kuma), "Run without
    Docker" (Kener). "Why it cannot run without Docker" and questions are none."""
    pattern = rf"\s{{0,3}}#{{1,6}}\s[^\w]*({_WAY}(?:non[- ]|without\s+){re.escape(name)})\W*$"
    if name == "docker" and (heading := _from_source(readme)):
        return heading
    for line in readme.splitlines():
        if (found := re.match(pattern, line, re.IGNORECASE)) and "?" not in line:
            return found[1]
        if name == "docker" and (found := NATIVE.match(line)):
            return found[1]
    return ""


def _from_source(readme: str) -> str:
    """The heading of a section that installs from source and does not use Docker for it."""
    lines, heading, level = readme.splitlines(), "", 0
    for line in lines:
        depth = len(mark[1]) if (mark := re.match(r"\s{0,3}(#{1,6})\s", line)) else 0
        if heading and depth and depth <= level:
            return heading
        if found := SOURCE.match(line):
            heading, level = found[2], len(found[1])
        elif heading and _has("docker", line):
            heading = ""
    return heading


def _has(name: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE) is not None


def _is_called_optional(name: str, quote: str) -> bool:
    word = rf"(?<!\w){re.escape(name)}(?!\w)"
    near = re.search(
        rf"{word}\W+(?:(?:is|are|\w+)\W+){{0,3}}?optional(?:ly)?\b|\boptional(?:ly)?\W+(?:\w+\W+){{0,3}}?{word}",
        quote,
        re.IGNORECASE,
    )
    return near is not None and not DENIAL.search(near[0])
