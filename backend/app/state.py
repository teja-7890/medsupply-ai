"""In-memory application state: base dataset, cached pipeline run, decisions and audit trail."""

from __future__ import annotations

import threading
from datetime import datetime

import pandas as pd

from .data.generator import generate
from .engines import forecast as fc
from .engines import pipeline
from .engines.types import Record


class AppState:
    """Holds the demo dataset, the latest pipeline run, user decisions and the audit trail.

    All mutations happen under `lock`; every change re-runs the pipeline so all pages stay consistent.
    """

    def __init__(self, seed: int = 42) -> None:
        self.lock = threading.Lock()
        self.reset(seed)

    def reset(self, seed: int = 42) -> None:
        """Regenerate the dataset, re-evaluate the forecasters, clear decisions and run the pipeline."""
        self.seed = seed
        self.dataset = generate(seed)
        self.evaluation = fc.backtest(fc.series_matrix(self.dataset.consumption))
        self.champion = self.evaluation["champion"]
        self.audit_accuracy = fc.accuracy_audit(self.dataset.consumption, self.champion)
        self.decisions: Record = {}
        self.audit: list[Record] = []
        self.run: Record = {}
        self.rerun()
        for rec in self.run["recommendations"]:
            self._log(rec["id"], "DETECTED", "system", rec["what"])
            self._log(rec["id"], "GENERATED", "system", rec["title"], dict(engine=rec["engine"]))

    def rerun(self) -> Record:
        """Run the pipeline on the current data and decisions."""
        self.run = pipeline.run(self.dataset, self.champion, self.evaluation["per_series"], decisions=self.decisions)
        return self.run

    def _log(self, rec_id: str, event: str, actor: str, note: str, details: Record | None = None) -> None:
        self.audit.append(
            dict(
                id=len(self.audit) + 1,
                recommendation_id=rec_id,
                event=event,
                actor=actor,
                note=note,
                details=details or {},
                at=datetime.now().isoformat(timespec="seconds"),
            )
        )

    def decide(self, rec_id: str, decision: str, note: str = "", actor: str = "District supply officer") -> Record:
        """Approve or reject a pending recommendation; approval applies it and re-runs the pipeline."""
        rec = next((candidate for candidate in self.run["recommendations"] if candidate["id"] == rec_id), None)
        if rec is None:
            raise KeyError(rec_id)
        if rec["status"] != "PENDING":
            raise ValueError(f"Recommendation already {rec['status']}")
        if decision == "reject":
            self.decisions[rec_id] = dict(status="REJECTED")
            self._log(rec_id, "REJECTED", actor, note or "Rejected", dict(title=rec["title"]))
            self.rerun()
            return dict(status="REJECTED")
        applied = self._apply(rec)
        self.decisions[rec_id] = dict(status="APPROVED")
        self._log(rec_id, "APPROVED", actor, note or "Approved", dict(title=rec["title"]))
        self.rerun()
        outcome = self._outcome(rec)
        self._log(rec_id, "OUTCOME", "system", outcome["summary"], outcome | applied)
        return dict(status="APPROVED", outcome=outcome)

    def _apply(self, rec: Record) -> Record:
        """Apply an approved recommendation to the simulated stock or order book."""
        if rec["type"] == "TRANSFER":
            return self._apply_transfer(rec["payload"])
        if rec["type"] == "EMERGENCY_PROCURE":
            return self._apply_order(rec["payload"])
        return dict(applied="flagged_for_fefo")

    def _apply_transfer(self, transfer: Record) -> Record:
        """Move the transferred units: take them from the donor's batches, add them as new batches at the recipient."""
        batches = self.dataset.batches
        new_rows: list[Record] = []
        for item in transfer["batches"]:
            index = batches.index[batches.id == item["batch_id"]][0]
            qty = int(item["quantity"])
            if batches.at[index, "quantity"] < qty:
                raise ValueError("Insufficient stock in source batch; transfer rejected")
            batches.at[index, "quantity"] = int(batches.at[index, "quantity"]) - qty
            row = batches.loc[index].to_dict()
            row.update(
                id=int(batches.id.max()) + 1 + len(new_rows),
                facility_id=transfer["to_id"],
                quantity=qty,
                received_date=self.dataset.as_of,
                batch_no=row["batch_no"] + "-T",
            )
            new_rows.append(row)
        self.dataset.batches = pd.concat([batches, pd.DataFrame(new_rows)], ignore_index=True)
        if (self.dataset.batches.quantity < 0).any():  # defensive: the check above makes this unreachable
            raise ValueError("Transfer would create negative inventory; rejected")
        return dict(applied="transfer", quantity=transfer["quantity"])

    def _apply_order(self, order: Record) -> Record:
        """Add the emergency purchase to the open orders, arriving after its lead time."""
        orders = self.dataset.orders
        new_order = dict(
            id=int(orders.id.max()) + 1,
            supplier_id=order["supplier_id"],
            facility_id=order["facility_id"],
            medicine_id=order["medicine_id"],
            quantity=order["quantity"],
            order_date=self.dataset.as_of,
            expected_day=int(order["lead_days"]),
            delay_days=0,
            status="ORDERED",
        )
        self.dataset.orders = pd.concat([orders, pd.DataFrame([new_order])], ignore_index=True)
        return dict(applied="order", quantity=order["quantity"])

    def _outcome(self, rec: Record) -> Record:
        """Describe the re-computed risk for the facilities a decision touched."""
        risk = self.run["risk"]
        names = self.dataset.facilities.set_index("id")["name"]
        parts = []
        for facility_id in rec["facility_ids"]:
            rows = risk[(risk.facility_id == facility_id) & (risk.medicine_id == rec["medicine_id"])]
            if not rows.empty:
                row = rows.iloc[0]
                parts.append(
                    f"{names.loc[facility_id]}: P(stockout 7d) now {row.p_stockout_7:.0%}, "
                    f"{row.days_of_stock} days of stock"
                )
        return dict(
            summary="Simulated outcome after re-running the pipeline: " + "; ".join(parts)
            if parts
            else "Batch flagged for first-expiry-first-out dispensing"
        )


class _SharedState:
    """Holds the single AppState of this process; built lazily, exactly once."""

    instance: AppState | None = None
    lock = threading.Lock()


def get_state() -> AppState:
    """Return the shared state, building it exactly once even under concurrent first requests."""
    if _SharedState.instance is None:
        with _SharedState.lock:
            if _SharedState.instance is None:
                _SharedState.instance = AppState()
    return _SharedState.instance
