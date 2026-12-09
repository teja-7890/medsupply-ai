"""CSV export with protection against spreadsheet formula injection (CWE-1236)."""

from __future__ import annotations

import csv
import io

from ..engines.types import Record

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: object) -> object:
    """Prefix text that a spreadsheet would execute as a formula with a single quote."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def to_csv(rows: list[Record], columns: list[tuple[str, str]]) -> str:
    """Render rows as CSV. `columns` is a list of (key, header) pairs, which also fixes the column order."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([header for _, header in columns])
    for row in rows:
        writer.writerow([safe_cell(row.get(key, "")) for key, _ in columns])
    return buf.getvalue()
