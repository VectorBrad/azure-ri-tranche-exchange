"""Decide which reservations should be split, and into what tranches."""

from __future__ import annotations

import re
from dataclasses import dataclass

from load_reservations import Reservation


@dataclass
class TranchePlanItem:
    original: Reservation
    tranche_quantities: list[int]


def _family_code(sku: str) -> str:
    """Normalize a VM SKU to a base-letter + version code, e.g. 'Standard_D2s_v3' -> 'dv3'."""
    s = sku.strip().lower().removeprefix("standard_")
    match = re.match(r"^([a-z]+?)\d+[a-z]*_v(\d+)$", s)
    if not match:
        return s
    base, version = match.groups()
    return f"{base}v{version}"


def is_retired(sku: str, retired_families: list[str]) -> bool:
    code = _family_code(sku)
    normalized_retired = {f.strip().lower() for f in retired_families}
    return code in normalized_retired


def tranche_quantities(quantity: int, tranche_size: int) -> list[int]:
    """Split into full tranche_size chunks, with any remainder as a final smaller chunk."""
    full_tranches = quantity // tranche_size
    remainder = quantity % tranche_size
    quantities = [tranche_size] * full_tranches
    if remainder:
        quantities.append(remainder)
    return quantities


def build_plan(reservations: list[Reservation], config: dict) -> list[TranchePlanItem]:
    plan = []
    tranche_sizes = config["tranche_sizes"]
    retired_families = config.get("retired_families", [])
    in_scope_types = set(config.get("in_scope_resource_types", tranche_sizes.keys()))
    suffix = config["tranche_suffix"]
    max_per_run = config.get("max_exchanges_per_run")

    for r in reservations:
        if r.resource_type not in in_scope_types:
            continue
        if r.name.endswith(suffix):
            continue  # already tranched in a prior run
        if is_retired(r.sku, retired_families):
            continue

        tranche_size = tranche_sizes.get(r.resource_type)
        if not tranche_size or r.quantity <= tranche_size:
            continue  # nothing to gain from splitting

        quantities = tranche_quantities(r.quantity, tranche_size)
        if len(quantities) < 2:
            continue
        plan.append(TranchePlanItem(original=r, tranche_quantities=quantities))

    if max_per_run is not None:
        plan = plan[:max_per_run]

    return plan
