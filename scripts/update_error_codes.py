"""Refresh the offline lookup's embedded data after editing docs/ERROR_CODES.zh-CN.md."""
from __future__ import annotations

import json
from pathlib import Path
import re


DOCS = Path(__file__).resolve().parents[1] / "docs"
GUIDE = DOCS / "ERROR_CODES.zh-CN.md"
LOOKUP = GUIDE.with_suffix(".html")
START = '<script type="application/json" id="entries">\n'


def entries():
    group = ""
    seen = set()
    for line in GUIDE.read_text(encoding="utf-8").splitlines():
        if line.startswith("##"):
            group = line.lstrip("# ")
        if not line.startswith("| `"):
            continue
        cells = [cell.strip().replace("`", "") for cell in line.strip("|").split("|")]
        code, meaning, *detail = cells
        if not group or not meaning or code.lower() in seen or len(detail) > 1:
            raise ValueError(f"Invalid or duplicate code row: {line}")
        seen.add(code.lower())
        # Keep this a plain text lookup, including links to other guide sections.
        meaning = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", meaning)
        yield [group, code, meaning, *detail]


def updated_html():
    head, tail = LOOKUP.read_text(encoding="utf-8").split(START)
    _, footer = tail.split("\n</script>", 1)
    rows = [json.dumps(row, ensure_ascii=False).replace("<", r"\u003c") for row in entries()]
    return head + START + "[\n" + ",\n".join(rows) + "\n]\n</script>" + footer


if __name__ == "__main__":
    LOOKUP.write_text(updated_html(), encoding="utf-8")
