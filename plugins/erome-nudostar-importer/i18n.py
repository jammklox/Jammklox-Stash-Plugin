"""Language of the messages the user sees: German when Stash's interface language
is German (Settings -> Interface -> Language), English otherwise.

Log lines stay English. Messages stored in the database (queue, list) keep the
language they were written in.
"""

_LANG = "en"


def set_language(code):
    global _LANG
    _LANG = "de" if str(code or "").lower().startswith("de") else "en"


def language():
    return _LANG


def tr(en, de):
    """Pick the English or German text."""
    return de if _LANG == "de" else en
