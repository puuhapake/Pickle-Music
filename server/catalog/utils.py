import re


def normalize(s):
    """Normalize key to ignore case, punctuation and whitespace."""
    if not s:
        return ""
    s = s.lower()

    def remove_punctuation(_s):
        return re.sub(r"[^\w\s]", "", _s)

    s = remove_punctuation(s)
    return " ".join(s.split())
