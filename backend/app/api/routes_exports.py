"""CSV exports for spreadsheets. Every cell is neutralised against formula injection (see `exports.to_csv`)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from .context import FacilityCode, resolve_context
from .exports import to_csv
from .rows import procurement_rows, transfer_rows

router = APIRouter(prefix="/api/export", tags=["exports"])


def _csv_response(text: str, filename: str) -> Response:
    """A downloadable CSV attachment."""
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/procurement.csv", response_class=Response)
def export_procurement(facility: FacilityCode = None) -> Response:
    """Purchase orders as CSV, ready to share with the procurement office."""
    columns = [
        ("urgency", "Urgency"),
        ("facility", "Facility"),
        ("medicine", "Medicine"),
        ("quantity", "Order quantity"),
        ("supplier", "Supplier"),
        ("expected_arrival", "Expected arrival"),
        ("unit_price", "Unit price (INR)"),
        ("cost", "Cost (INR)"),
        ("reorder_point", "Reorder point"),
        ("position", "Inventory position"),
    ]
    return _csv_response(to_csv(procurement_rows(resolve_context(facility)), columns), "medsupply-orders.csv")


@router.get("/transfers.csv", response_class=Response)
def export_transfers() -> Response:
    """The proposed transfer plan as CSV, for dispatch planning."""
    columns = [
        ("from_name", "From"),
        ("to_name", "To"),
        ("medicine", "Medicine"),
        ("quantity", "Quantity"),
        ("eta_hours", "ETA (hours)"),
        ("distance_km", "Distance (km)"),
        ("cost", "Cost (INR)"),
        ("rescued_units", "Units saved from expiry"),
    ]
    return _csv_response(to_csv(transfer_rows(), columns), "medsupply-transfers.csv")
