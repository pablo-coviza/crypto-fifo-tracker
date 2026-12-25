"""Actual weights against target weights. Pure: takes values in EUR, returns the weights report."""
from __future__ import annotations

from decimal import Decimal


def weights(value_by_group: dict[str, Decimal], targets: dict[str, dict], band_pp: float | None) -> dict:
    total = sum(value_by_group.values()) or Decimal(1)
    rows = {}
    groups = set(value_by_group) | set(targets)
    for g in sorted(groups, key=lambda x: (x not in targets, x)):
        value = value_by_group.get(g, Decimal(0))
        weight = value / total * 100
        target = Decimal(str(targets[g]["weight"])) if g in targets else None
        block = targets[g]["block"] if g in targets else "outside"
        deviation = (weight - target) if target is not None else None
        alert = bool(band_pp is not None and deviation is not None and abs(deviation) > Decimal(str(band_pp)))
        rows[g] = {"value_eur": value, "weight": weight, "target": target, "deviation_pp": deviation,
                   "block": block, "alert": alert}
    core = sum(r["value_eur"] for r in rows.values() if r["block"] == "core")
    satellite = sum(r["value_eur"] for r in rows.values() if r["block"] == "satellite")
    outside = sum(r["value_eur"] for r in rows.values() if r["block"] == "outside")
    core_target = sum(Decimal(str(t["weight"])) for t in targets.values() if t["block"] == "core")
    return {
        "total_eur": total,
        "groups": rows,
        "core_pct": core / total * 100,
        "satellite_pct": satellite / total * 100,
        "outside_pct": outside / total * 100,
        "core_target_pct": core_target,
    }
