"""Make text that the model wrote safe to LOOK at.

Everything the model writes ends up in front of you sooner or later: in a
replay of the run, in the patch of its changes. Text can carry characters that
do things to the program showing it:

  * escape codes repaint a terminal, move the cursor, or (OSC 52) set the clipboard
  * "bidi" marks make text display in a different order than it is stored, so
    code can look harmless and be something else
  * zero-width characters hide differences between two names

`visible` spells every such character out (ESC becomes the four characters
\\x1b). Nothing is removed, so you can still see that it was there.
"""
from __future__ import annotations

import re
import unicodedata

_PLAIN = re.compile(r"[\t\n\x20-\x7e]*\Z")
# Unicode categories that are never ordinary visible text:
# Cc control, Cf format (bidi marks, zero-width, soft hyphen), Cs lone surrogate
# (text that was not valid UTF-8), Co private use, Cn unassigned, Zl/Zp line and
# paragraph separators (they break lines in some programs and not in others).
_HIDDEN = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}


def visible(text: str) -> str:
    """`text` with every display-changing character written as \\xNN or \\uNNNN."""
    if _PLAIN.match(text):
        return text                      # the common case, and the fast one
    out: list[str] = []
    for ch in text:
        if ch in "\t\n" or (unicodedata.category(ch) not in _HIDDEN):
            out.append(ch)
        else:
            code = ord(ch)
            out.append(f"\\x{code:02x}" if code < 256 else f"\\u{code:04x}")
    return "".join(out)
