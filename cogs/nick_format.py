# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import unicodedata

from . import hardcoded_config as cfg


def extract_plain_name(nick: str) -> str:
    """Return only letters/numbers/spaces from a decorated Discord nickname."""
    chars: list[str] = []
    for ch in nick or "":
        category = unicodedata.category(ch)
        if category[0] in {"L", "N"} or ch.isspace():
            chars.append(ch)
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def strip_nick_decoration(nick: str) -> str:
    """
    Remove known role decorations first, then drop remaining symbols/emojis.
    This also repairs broken names like "『(🌑)』name』" back to "name".
    """
    name = (nick or "").strip()
    changed = True
    while changed:
        changed = False
        for prefix in sorted(cfg.ALL_KNOWN_PREFIXES, key=len, reverse=True):
            if name.startswith(prefix):
                name = name[len(prefix):].strip()
                changed = True
                break
        for suffix in sorted(cfg.ALL_KNOWN_SUFFIXES, key=len, reverse=True):
            if name.endswith(suffix):
                name = name[:-len(suffix)].strip()
                changed = True
                break

    plain = extract_plain_name(name)
    return plain or name.strip()
