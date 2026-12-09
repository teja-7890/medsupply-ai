"""Type aliases shared by the engines."""

from __future__ import annotations

from typing import Any

Key = tuple[int, int]  # (facility_id, medicine_id)
Record = dict[str, Any]  # one JSON-ready row: a transfer, an order, a recommendation, an audit entry
