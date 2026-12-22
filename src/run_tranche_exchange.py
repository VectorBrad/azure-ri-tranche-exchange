"""CLI entrypoint: plan and execute the RI tranche-exchange automation.

Usage:
    python run_tranche_exchange.py \
        --csv path/to/reservedInstances.csv \
        --config ../config/tranche_config.yaml
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from exchange_client import calculate_exchange, execute_exchange, get_client
from load_reservations import load_reservations
from tranche_planner import build_plan

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tranche-split large RIs before the Feb 2027 exchange rule change."
    )
    parser.add_argument("--csv", required=True, help="Path to the Azure RI export CSV.")
    parser.add_argument("--config", required=True, help="Path to tranche_config.yaml.")
    parser.add_argument(
        "--log-dir",
        default="run_logs",
        help="Directory to write the JSON run log to (created if missing).",
    )
    return parser.parse_args()


def run() -> int:
    args = parse_args()

    config = yaml.safe_load(Path(args.config).read_text())
    reservations = load_reservations(args.csv)
    plan = build_plan(reservations, config)

    logger.info(
        "Loaded %d reservations, %d selected for tranche-exchange", len(reservations), len(plan)
    )
    if not plan:
        logger.info("Nothing to do.")
        return 0

    client = get_client()
    run_log = []

    for item in plan:
        original = item.original
        entry = {
            "original_name": original.name,
            "original_reservation_id": original.reservation_resource_id,
            "original_quantity": original.quantity,
            "tranche_quantities": item.tranche_quantities,
        }
        try:
            quote = calculate_exchange(client, item, config)
            policy_errors = (
                quote.properties.policy_result.policy_errors
                if quote.properties.policy_result
                else None
            )
            if policy_errors:
                logger.warning("%s rejected by policy: %s", original.name, policy_errors)
                entry["status"] = "rejected"
                entry["policy_errors"] = [str(e) for e in policy_errors]
                run_log.append(entry)
                continue

            result = execute_exchange(client, quote.properties.session_id)
            entry["status"] = result.status
            entry["net_payable"] = (
                {
                    "amount": result.properties.net_payable.amount,
                    "currency": result.properties.net_payable.currency_code,
                }
                if result.properties.net_payable
                else None
            )
            logger.info(
                "Exchanged %s -> %d tranches (%s)",
                original.name,
                len(item.tranche_quantities),
                entry["status"],
            )
        except Exception as exc:  # noqa: BLE001 - log and move on so one bad RI doesn't halt the run
            logger.error("Failed to exchange %s: %s", original.name, exc)
            entry["status"] = "error"
            entry["error"] = str(exc)
        run_log.append(entry)

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"run_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    log_path.write_text(json.dumps(run_log, indent=2))
    logger.info("Run log written to %s", log_path)

    return 0


if __name__ == "__main__":
    sys.exit(run())
