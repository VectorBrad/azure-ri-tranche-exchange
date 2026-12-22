"""Load and normalize an Azure Reserved Instance export CSV.

Expected columns (as exported from the Azure portal's Reservations list):
Name, Reservation Id, Reservation order Id, Status, Expiration date,
Purchase date, Term, Scope, Scope subscription, Scope resource group,
Type, Product name, Region, Quantity, Utilization % 1/7/30 Day, Deep link.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass


@dataclass
class Reservation:
    name: str
    reservation_id: str
    reservation_order_id: str
    status: str
    term: str
    scope_type: str  # "Shared" or "Single"
    billing_scope_id: str | None  # "/subscriptions/<id>", or None for Shared
    resource_type: str  # Azure ReservedResourceType enum value
    sku: str
    region: str
    quantity: int

    @property
    def reservation_resource_id(self) -> str:
        return (
            f"/providers/microsoft.capacity/reservationOrders/"
            f"{self.reservation_order_id}/reservations/{self.reservation_id}"
        )


def _normalize_scope(scope: str, scope_subscription: str) -> tuple[str, str | None]:
    if scope.strip().lower() == "shared":
        return "Shared", None
    return "Single", f"/subscriptions/{scope_subscription.strip()}"


def load_reservations(csv_path: str) -> list[Reservation]:
    reservations = []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row["Status"].strip().lower() != "succeeded":
                continue
            scope_type, billing_scope_id = _normalize_scope(
                row["Scope"], row["Scope subscription"]
            )
            reservations.append(
                Reservation(
                    name=row["Name"].strip(),
                    reservation_id=row["Reservation Id"].strip(),
                    reservation_order_id=row["Reservation order Id"].strip(),
                    status=row["Status"].strip(),
                    term=row["Term"].strip(),
                    scope_type=scope_type,
                    billing_scope_id=billing_scope_id,
                    resource_type=row["Type"].strip(),
                    sku=row["Product name"].strip(),
                    region=row["Region"].strip(),
                    quantity=int(row["Quantity"].strip()),
                )
            )
    return reservations
