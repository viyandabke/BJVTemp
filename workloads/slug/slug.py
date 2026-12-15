"""Small text-to-slug utility."""

from __future__ import annotations

import re


def slugify(text: str) -> str:
    value = re.sub(r"[^\w]+", "-", text.lower()).strip("-")
    return value.encode("ascii", errors="replace").decode("ascii")
