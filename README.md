# netbox-sot-bootstrap

Load a complete, synthetic global-enterprise NetBox Source of Truth from version-controlled
CSV files. The data is validated before anything touches the API, and every re-run is idempotent.

> **Status: work in progress.** The dataset is complete. The validator and loader are being
> built (see [Roadmap](#roadmap)). This is a lab project; nothing here runs in production.

## The problem

Adopting NetBox starts with a data-onboarding project: thousands of objects that reference
each other (region → site → location → rack → device → cable), usually imported by hand
through CSV uploads in the right order. One typo in a parent name fails a batch halfway,
a re-run creates duplicates, and nobody can say whether the database still matches the files.

## How it works (target design)

Every run follows the same four beats:

1. **Trigger:** a change to `data/` merged to `main`, or a manual run.
2. **Pre-flight (offline):** every row matches a schema, every reference resolves to an
   object defined earlier in load order, names/slugs/VIDs are unique, prefixes are valid
   networks. Bad data fails here, before a single API call.
3. **Execute:** files load in `NN_` order. Each object is *ensured*: created if missing,
   updated if its fields drifted, never deleted.
4. **Verify:** object counts match the files, and an immediate second run reports
   **zero changes** (the idempotency proof).

## Dataset

A fictional enterprise, sized to behave like a real one.

| Object | Records | File |
|---|---:|---|
| Regions (continent → country → city) | 135 | `01_regions.csv` |
| Sites (DC / HQ / branch) | 59 | `05_sites.csv` |
| Locations (halls, MDFs, IDFs, floors) | 252 | `07_locations.csv` |
| Racks | 264 | `08_racks.csv` |
| Devices (network) + ESXi hosts | 351 + 18 | `16_…`, `17_…` |
| Circuits | 73 | `12_circuits.csv` |
| VLANs / prefixes | 362 / 386 | `13_…`, `14_…`, `15_…` |
| Cables / LAG members | 48 / 72 | `22_…`, `21_…` |
| Virtual machines | 60 | `25_virtual_machines.csv` |
| Wireless LANs | 159 | `28_wireless_lans.csv` |
| Config contexts (per region) | 4 | `29_config_context_*.json` |

The `NN_` prefix *is* the load order: each file only references objects from lower numbers.

**Known gap:** some objects the data references are not defined in `data/` yet. Examples are
tenants, site groups, rack types and roles, circuit types, VRFs, contacts and contact roles.
Partial definitions live in `legacy/static_inventory/`. Finding the complete list is the
validator's first job.

Background on the naming and addressing plan is in [`docs/dataset.md`](docs/dataset.md).

## Repository layout

```
data/                      ordered dataset: the single input
src/netbox_sot_bootstrap/  the package (validator, loader, CLI as they land)
tests/                     pytest, offline by default
docs/                      dataset background
legacy/                    earlier scripts + superseded dataset, reference only
.github/workflows/ci.yml   lint, type-check, tests, secret scan
```

## Development (WSL / Linux)

```bash
sudo apt install -y python3-venv          # once, on Ubuntu
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install                         # ruff, gitleaks, hygiene hooks on every commit
pytest
```

Credentials come only from the environment. Copy `.env.example` to `.env`, which git ignores.

## CI

| Job | What it enforces |
|---|---|
| `lint` | `ruff check`, `ruff format --check`, `mypy --strict` on `src/` |
| `test` | `pytest` on Python 3.11 and 3.12 |
| `secrets` | gitleaks scan of the working tree |

Planned: an integration job that starts an ephemeral NetBox (netbox-docker), loads the
dataset, asserts object counts, and proves a second run changes nothing.

## Roadmap

- [x] Dataset restructured into ordered `data/` files
- [x] Tooling: packaging, lint, type-check, tests, pre-commit, CI, secret scanning
- [ ] Offline validator: row schemas + reference resolution; CI fails on bad data
- [ ] Make `data/` self-contained (define every referenced object)
- [ ] Idempotent loader: ensure/upsert, dry-run (`plan`) mode, per-file change summary
- [ ] Integration CI against netbox-docker: load, count, re-run = zero changes
- [ ] CLI: `validate` · `plan` · `apply`

## Legacy

`legacy/` holds the first-generation scripts and a smaller, superseded dataset. They are kept
as a reference while their useful parts are ported into `src/`. They are not packaged, linted
or tested, and will be deleted once the loader replaces them.

## License

Apache-2.0
