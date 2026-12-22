# RI Tranche-Exchange Automation

Splits large Azure Reserved Instances into smaller tranches. The tranche_config.yaml contains parameters you may edit based on desered end state of new reservations.

> **Use at your own risk.** This tool executes real reservation exchanges
> and purchases, with **no dry-run mode**. This will cost you money. There is no undo.

## Contents

- [Why](#why)
- [How it works](#how-it-works)
- [Project layout](#project-layout)
- [Configuration](#configuration)
- [Producing the input CSV](#producing-the-input-csv)
- [Shared-scope RIs](#shared-scope-ris)
- [Permissions](#permissions)
- [Running it](#running-it)
- [Known limitations](#known-limitations)
- [Credits](#credits)

## Why

Starting February 2027, Microsoft is removing general RI-exchange rights. Each existing
RI retains 1 "grandfathered" exchange, usable on or after Feb 1.
A large RI (e.g. 150 VM instances) only gets one more exchange.
Splitting it into 3 tranches of 50 increases our flexibility to 3 exchanges over the same number of instances.

This tool can help you automate exchanges into smaller tranches while exchanges are still unrestricted.
Note that each new tranche is a fresh purchase that starts a new 12- or
36-month term, which commits additional dollars and time to Azure.

## How it works

1. Reads an Azure Reservations export CSV (see
   [Producing the input CSV](#producing-the-input-csv)).
2. Applies `config/tranche_config.yaml` to decide which RIs to split, by how
   much, and which to skip (already tranched, out of scope, or a retired
   family Microsoft won't let us exchange anyway).
3. For each selected RI, calls the Azure `calculateExchange` API for a quote,
   then `exchange` to execute, returning the one original RI and purchasing
   N new tranche RIs in a single round trip.
4. Writes a JSON log of every attempt (success, policy rejection, or error)
   to `run_logs/run_<timestamp>.json`.

## Project layout

```
config/tranche_config.yaml   # tranche sizes, retired families, throttling, naming
src/load_reservations.py     # parses the RI export CSV
src/tranche_planner.py       # decides what to split and into what tranches
src/exchange_client.py       # calls the Azure calculateExchange / exchange APIs
src/run_tranche_exchange.py  # CLI entrypoint
run_logs/                    # JSON log of each run (gitignored)
```

## Configuration

Edit `config/tranche_config.yaml`:

| Setting | Meaning |
|---|---|
| `tranche_sizes` | Max units per new tranche, per resource type. Default: 50 VM instances, 32 SQL vCores. |
| `tranche_suffix` | Appended to every tranche's name (default `_Feb2027Tranche`). Also used to detect already-tranched RIs on re-run. |
| `retired_families` | VM families to skip. Start from [Microsoft's retirement list](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/lifecycle/retirements-and-capacity-restrictions); this is a maintained list, not auto-synced. |
| `max_exchanges_per_run` | Caps how many *original* RIs are exchanged in one run (not the tranche count). |
| `in_scope_resource_types` | Restricts the tool to `VirtualMachines` and `SqlDatabases` only. |

**Splitting rule:** an RI with quantity `N` and tranche size `T` becomes
`N // T` full tranches of size `T`, plus one smaller tranche of `N % T` if
there's a remainder. Example: 170 VM instances at tranche size 50 →
`[50, 50, 50, 20]` (4 tranches). The original RI does not survive; the
exchange fully consumes it.

An RI is skipped entirely if: its resource type isn't in scope, its name
already carries the tranche suffix, it's a retired family, or its quantity
is already at or below the tranche size (nothing to gain by splitting).

## Producing the input CSV

Azure portal → Cost Management + Billing → Reservations → export the
reservations list to CSV. To limit a run to certain subscriptions, resource
types, or quantities, trim the CSV before passing it in.

## Shared-scope RIs

The portal's CSV export shows `Scope subscription` as `All subscriptions`
for Shared-scope RIs. It doesn't say which subscription bills for them, and
the exchange API requires that billing subscription (`billingScopeId`).

No manual config is needed: for any RI where the CSV doesn't give a billing
subscription, `exchange_client.py` calls the Reservation `GET` API
(`client.reservation.get`), which always returns `billingScopeId`. That
costs one extra API call per Shared-scope RI. Single-scope RIs skip the
lookup.

## Permissions

The identity running this tool needs:
- **Reservation Purchaser**, to buy the new tranche RIs. Microsoft documents
  [Owner or Reservation Purchaser on an eligible subscription](https://learn.microsoft.com/en-us/azure/cost-management-billing/reservations/manage-reserved-vm-instance)
  for purchases. Under an Enterprise Agreement, [billing roles](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/understand-ea-roles)
  such as EA purchaser also apply.
- **Reservations Administrator** (tenant-wide), to exchange existing RIs
  across the full reservation estate without per-RI Owner grants. Exchange
  uses the `Microsoft.Capacity/calculateexchange/action` and
  `Microsoft.Capacity/exchange/action` [permissions](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/general),
  which Reservation Purchaser doesn't include. The Administrator role
  includes [`Microsoft.Capacity/*/action`](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/management-and-governance).

Microsoft doesn't publish a minimum role for exchanges, and these roles have
not been confirmed in a live run. A reservation also inherits permissions
from its reservation order, so the identity may need to be on the order too.

Most organizations grant these through security groups. Confirm whichever
identity you run as (your own account, a service principal, or a Managed
Identity) holds both roles before running for real.

## Running it

**Interactive (simplest, for testing or a demo):**

```
pip install -r requirements.txt
az login   # as a user holding the roles above
python src/run_tranche_exchange.py --csv path/to/reservedInstances.csv --config config/tranche_config.yaml
```

No `.env` and no secret to manage: `DefaultAzureCredential` picks up your
`az login` session.

**Unattended (e.g. a scheduled task with no one logged in):**

```
pip install -r requirements.txt
cp .env.example .env   # fill in AZURE_TENANT_ID / AZURE_CLIENT_ID / AZURE_CLIENT_SECRET
                       # for a service principal holding the roles above
python src/run_tranche_exchange.py --csv path/to/reservedInstances.csv --config config/tranche_config.yaml
```

**Recurring (recommended for production): Azure Function, timer-triggered**
- Deploy `src/` as a Python Azure Function with a timer trigger (daily or
  weekly, whatever cadence you agree on).
- Give the Function a **system-assigned Managed Identity** and grant that
  identity the roles above, instead of using a service principal secret.
- No code changes needed: `DefaultAzureCredential` picks up the Managed
  Identity automatically. `.env` values are only used locally.
- The RI export CSV must still be produced and placed where the Function
  can read it , or swapped for a direct Reservation Order API pull.

After every run, review `run_logs/run_<timestamp>.json`. It records every RI
considered, the tranche breakdown attempted, and whether it succeeded, was
rejected by Azure's policy check, or errored.

## Known limitations

- **No dry-run mode** (a deliberate decision). Every run that finds eligible
  RIs attempts a real exchange. Keep `max_exchanges_per_run` conservative
  until you trust the results.
- **Retired-family list is manually maintained.** Azure's own API rejects
  ineligible exchanges with a policy error regardless, so an out-of-date
  list causes wasted, logged attempts, not incorrect exchanges.
