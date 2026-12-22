"""Thin wrapper around the Microsoft.Capacity calculateExchange / exchange APIs.

API reference:
https://learn.microsoft.com/en-us/rest/api/reserved-vm-instances/calculate-exchange/post
https://learn.microsoft.com/en-us/rest/api/reserved-vm-instances/exchange/post
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from azure.identity import DefaultAzureCredential
from azure.mgmt.reservations import ReservationsMgmtClient

from tranche_planner import TranchePlanItem

logger = logging.getLogger(__name__)


def _tranche_display_name(resource_type: str, suffix: str, index: int, total: int) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%m-%d-%Y_%H-%M")
    return f"{resource_type}_RI_{timestamp}{suffix}_{index}of{total}"


def _billing_scope_id(client: ReservationsMgmtClient, item: TranchePlanItem) -> str:
    """Return the subscription that bills for this RI.

    The CSV export only carries this for Single-scope RIs ("Scope subscription").
    Shared-scope RIs show "All subscriptions" instead, so for those we look it up
    directly from the Reservation resource, which always carries billingScopeId
    regardless of applied scope.
    """
    original = item.original
    if original.billing_scope_id:
        return original.billing_scope_id

    reservation = client.reservation.get(
        reservation_order_id=original.reservation_order_id,
        reservation_id=original.reservation_id,
    )
    billing_scope_id = reservation.properties.billing_scope_id
    if not billing_scope_id:
        raise ValueError(f"{original.name}: Reservation resource has no billingScopeId.")
    return billing_scope_id


def _build_purchase_requests(
    client: ReservationsMgmtClient, item: TranchePlanItem, config: dict
) -> list[dict]:
    original = item.original
    billing_scope_id = _billing_scope_id(client, item)
    total = len(item.tranche_quantities)
    requests = []
    for i, qty in enumerate(item.tranche_quantities, start=1):
        properties = {
            "appliedScopeType": original.scope_type,
            "billingPlan": "Upfront",
            "billingScopeId": billing_scope_id,
            "displayName": _tranche_display_name(
                original.resource_type, config["tranche_suffix"], i, total
            ),
            "quantity": qty,
            "renew": False,
            "reservedResourceType": original.resource_type,
            "term": original.term,
        }
        if original.resource_type == "VirtualMachines":
            properties["reservedResourceProperties"] = {"instanceFlexibility": "On"}
        requests.append(
            {
                "location": original.region,
                "properties": properties,
                "sku": {"name": original.sku},
            }
        )
    return requests


def calculate_exchange(client: ReservationsMgmtClient, item: TranchePlanItem, config: dict):
    original = item.original
    body = {
        "properties": {
            "reservationsToExchange": [
                {
                    "reservationId": original.reservation_resource_id,
                    "quantity": original.quantity,
                }
            ],
            "reservationsToPurchase": _build_purchase_requests(client, item, config),
        }
    }
    logger.info("Requesting quote for %s (%d instances)", original.name, original.quantity)
    return client.calculate_exchange.begin_post(body=body).result()


def execute_exchange(client: ReservationsMgmtClient, session_id: str):
    logger.info("Executing exchange for session %s", session_id)
    body = {"properties": {"sessionId": session_id}}
    return client.exchange.begin_post(body=body).result()


def get_client() -> ReservationsMgmtClient:
    return ReservationsMgmtClient(credential=DefaultAzureCredential())
