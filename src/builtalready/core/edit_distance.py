"""Whether a word is a mistyped command (pure)."""

SHORT = 4  # letters: "nest" is not a mistyped "news", nor "helm" a "help"


def is_one_typo(word: str, name: str) -> bool:
    """Tell whether one slip of the finger turns `name` into `word`: a letter missing or too much,
    two neighbours swapped or, in a longer name, one wrong letter."""
    if word == name:
        return False
    if len(word) == len(name):
        wrong = [i for i, (a, b) in enumerate(zip(word, name, strict=True)) if a != b]
        if len(wrong) == 1:
            return len(name) > SHORT
        first, last = wrong[0], wrong[-1]
        return (len(wrong), last - first) == (2, 1) and word[first] + word[last] == (
            name[last] + name[first]
        )
    shorter, longer = sorted((word, name), key=len)
    return shorter in {longer[:i] + longer[i + 1 :] for i in range(len(longer))}
