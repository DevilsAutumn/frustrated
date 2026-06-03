from __future__ import annotations

import unicodedata

# Newlines and tabs are legitimate inside a multi-line note; every other control
# or format character is not. Stripping them keeps NUL out of stored text (a
# hard error on Postgres) and removes invisible/bidi-override characters that can
# be used to spoof how a name or message renders.
_KEEP = {"\n", "\t"}


def _is_stripped(char: str, *, allow_newlines: bool) -> bool:
    if allow_newlines and char in _KEEP:
        return False
    # Category group "C" covers control, format, surrogate, private-use and
    # unassigned code points.
    return unicodedata.category(char)[0] == "C"


def clean_text(value: str, *, allow_newlines: bool = False) -> str:
    """Drop control/format characters from user-supplied text.

    Single-line fields (emails, display names) drop newlines and tabs too;
    multi-line fields keep them by passing ``allow_newlines=True``.
    """

    return "".join(c for c in value if not _is_stripped(c, allow_newlines=allow_newlines))
