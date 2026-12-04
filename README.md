# netbox-sot-bootstrap

[![ci](https://github.com/DadaKhalandar26/netbox-sot-bootstrap/actions/workflows/ci.yml/badge.svg)](https://github.com/DadaKhalandar26/netbox-sot-bootstrap/actions/workflows/ci.yml)

Load a complete, synthetic global-enterprise NetBox Source of Truth from version-controlled
CSV files. The data is validated before anything touches the API, and every re-run is idempotent.

> **Status: v1.0.0.** The offline validator and the loader (`plan` / `apply`) cover every data
> file, `00_` → `30_` (3,289 rows). On every pull request, CI loads the whole dataset into a
> throwaway NetBox 4.6 and 4.7 and proves that a second run changes nothing. This is a lab
> project; nothing here runs in production. See [CHANGELOG.md](CHANGELOG.md).

## Quick start

```bash
pip install -e .
netbox-sot validate                # offline: checks every file in ./data
cp .env.example .env               # set NETBOX_URL and NETBOX_TOKEN for an EMPTY lab NetBox
netbox-sot plan                    # read-only: what would change
netbox-sot apply                   # shows the plan, asks, then loads
netbox-sot plan --detailed-exitcode   # exit 0: NetBox matches data/
```

The dataset is fictional. Load it into a NetBox you can throw away, never into one that holds
real data: `apply` never deletes, but it does update objects whose names match the dataset.

## The problem

Adopting NetBox starts with a data-onboarding project: thousands of objects that reference
each other (region → site → location → rack → device → cable), usually imported by hand
through CSV uploads in the right order. One typo in a parent name fails a batch halfway,
a re-run creates duplicates, and nobody can say whether the database still matches the files.

## How it works

Every run follows the same four beats:

1. **Pre-flight (offline):** every row matches a schema, every reference resolves to an
   object defined earlier in load order, names/slugs/VIDs are unique, prefixes are valid
   networks. Bad data fails here, before a single API call.
2. **Plan:** each row is compared with NetBox by its natural key, and the differences are shown
   by name, field by field.
3. **Apply:** files load in `NN_` order. Each object is *ensured*: created if missing,
   updated if its fields drifted, never deleted.
4. **Verify:** object counts match the files, and an immediate second run reports
   **zero changes** (the idempotency proof). CI does this on every pull request.

## Dataset

A fictional enterprise, sized to behave like a real one.

| Object | Records | File |
|---|---:|---|
| Tenants / site groups | 1 / 3 | `00_tenants.csv`, `00_site_groups.csv` |
| Regions (continent → country → state → city) | 148 | `01_regions.csv` |
| Sites (DC / HQ / branch) | 59 | `05_sites.csv` |
| Manufacturers / device roles / platforms (network OS + VM guest OS) | 6 / 13 / 9 | `02_…`, `03_…`, `04_…` |
| Device types (NetBox devicetype-library YAML) | 14 | `device_types/<Maker>/<model>.yaml` |
| Locations (halls, MDFs, IDFs, floors) | 252 | `07_locations.csv` |
| Rack roles / rack types | 4 / 4 | `07a_rack_roles.csv`, `07b_rack_types.csv` |
| Racks | 264 | `08_racks.csv` |
| Devices (network) + ESXi hosts | 351 + 18 | `16_…`, `17_…` |
| Power panels / feeds / PDUs (2 panels, 2 feeds per core rack, 6 DCs) | 12 / 24 / 24 | `18_…`, `19_…`, `20_…` |
| Providers / circuit types / accounts / provider networks | 24 / 3 / 24 / 17 | `09_…`, `09a_…`, `10_…`, `11_…` |
| Circuits | 73 | `12_circuits.csv` |
| VLAN groups / VLANs (one group per site) | 59 / 362 | `06_vlan_groups.csv`, `13_vlans.csv` |
| VRFs / prefix & VLAN roles | 2 / 6 | `12a_vrfs.csv`, `12b_ipam_roles.csv` |
| Prefixes: regional containers / site prefixes | 24 / 362 | `14_…`, `15_…` |
| Port channels (24 LAGs + 48 members) / cables (leaf ↔ ESX host, 25G) | 72 / 48 | `21_…`, `22_…` |
| Cluster types / vSphere clusters (one per DC) / ESX hosts in them | 1 / 6 / 18 | `22a_…`, `23_…`, `24_…` |
| Virtual machines / their IP addresses | 60 / 60 | `25_…`, `26_…` |
| WLAN groups / wireless LANs (corporate, guest, IoT per site) | 9 / 159 | `27_…`, `28_…` |
| Config contexts (DNS, NTP, syslog per region) | 4 | `29_config_context_*.json` |
| Contact roles / contacts / site contact assignments | 3 / 38 / 124 | `29a_…`, `29b_…`, `30_…` |

The `NN_` prefix *is* the load order: each file only references objects from lower numbers.
A letter after the number (`07a_`, `07b_`) slots a file in between two numbers without
renumbering the rest; sorted by name, `07_` < `07a_` < `07b_` < `08_`.

Device types are one YAML file per model in the community
[devicetype-library](https://github.com/netbox-community/devicetype-library) format, so a
library file can be dropped in as is. They depend only on manufacturers and load right after
`02_`. Their heights and depths drive the rack checks; their interface lists drive the
port-channel and cable checks.

Config contexts use NetBox's own shape, one JSON file each: `name`, `weight`, `regions` (by
name) and the settings under `data`. **No credentials live in `data/`:** the validator rejects
config-context keys such as `community`, `password`, `secret` or `api_key`.

**Known gap:** circuits have no terminations yet, so they are not tied to a site.

Prefixes name their **site** and VLAN **VID**; the VLAN is that VID in the site's VLAN group.
Clusters name their **site** too, and every VM IP is an explicit address (`10.1.51.11/24`),
never "the next free one", so a re-run assigns the same addresses.
No file holds a NetBox database ID.

Background on the naming and addressing plan is in [`docs/dataset.md`](docs/dataset.md).

## Validate the data

```bash
netbox-sot validate                 # checks ./data, never contacts NetBox
netbox-sot validate -d path/to/data
```

Every problem is reported at once, pointing at the exact file, line and column. Exit code `1`
means errors, `0` means clean (warnings allowed), `2` means the folder does not exist.

What it checks (every file in `data/`, from `00_tenants` to `30_contact_assignments`,
including `device_types/` and the `29_config_context_*.json` files):

| Check | Example error |
|---|---|
| Required columns present, rows the same width as the header | `row has 3 values but the header has 4` |
| Required cells filled; slugs `^[-a-z0-9_]+$`; NetBox field lengths | `slug may only contain lowercase letters…` |
| `status` is a NetBox choice; racks use NetBox's **rack** list (`reserved`, `available`, …) | `must be one of 'reserved', 'available', …` |
| Rack roles: colour is 6 lowercase hex digits. Rack types: form factor, width (10/19/21/23"), height 1–100U | `must be 6 lowercase hex digits without '#'…` |
| Names and slugs unique (locations and racks: unique **per site**; rack type models: unique in the file) | `duplicate region slug, first used on line 4` |
| A region's or site group's parent is defined **above** it in the same file | `parent region is not defined in 01_regions.csv` |
| A site's region, group and tenant exist; a location's site and tenant exist | `site is not defined in 05_sites.csv` |
| A location's parent, and a rack's location, are at the **same site** | `location exists, but not at site …` |
| A rack type's manufacturer exists; a rack's role, rack type and tenant exist | `rack type is not defined in 07b_rack_types.csv` |
| Accounts and provider networks: provider exists; names (and account numbers) unique **per provider** | `duplicate account number for this provider…` |
| A circuit's provider and type exist; its account belongs to the **same** provider; circuit IDs unique per provider; `commit_rate` whole kbps | `provider account belongs to 'Orange', not 'NTT'…` |
| VLANs: VID 1–4094, unique per group; group and role exist; one VLAN group per site | `duplicate VID in this VLAN group…` |
| Prefixes: a real network (no host bits), unique per VRF, no overlaps; VRF exists | `has host bits set; the network is 10.0.9.0/24` |
| A site prefix sits inside a **container** of the same VRF, and its VLAN is in **its site's** VLAN group | `VLAN 110 is not defined in 'BO1-VLANS', the VLAN group of site …` |
| Device types: valid YAML, height in ½U steps, manufacturer exists, model unique per manufacturer, interface names unique | `duplicate interface name, first used at interfaces.0` |
| A device's role, type (for its manufacturer), platform (same manufacturer), site, location and rack exist and agree; names unique across all device files | `rack 'RK-01' is in location 'Room A', not 'Floor 01'` |
| A racked device fits below the top of its rack and shares no unit with another device (full-depth devices block both faces) | `U5 (rear) of rack 'RK-02' is already taken by 'SPINE-01'` |
| Power panels: site and location exist, names unique per site. Feeds: panel and rack at the feed's site and location, names unique per panel | `power panel 'PANEL-A' is in location 'Room A', not 'Floor 01'` |
| Feeds: NetBox's status, type, supply and phase choices; voltage not 0, amperage ≥ 1, utilisation 1–100 %; only DC may be negative, DC is never three-phase | `only a DC feed can have a negative voltage` |
| PDUs are devices: same role, type, rack and unique-name checks; 0U, so a face and no position | `device type is not defined in device_types/APC/` |
| Port channels: the device exists; a member is an interface of its device type, with the same type, and its LAG is defined **above** it on the same device; a LAG reuses no physical name and joins no other LAG | `device type 'Nexus 93180YC-FX' defines Ethernet1/3 as '25gbase-x-sfp28'` |
| Cables: NetBox's cable types, statuses and length units; both ends are physical interfaces of their device types (never a LAG), each cabled once; a length needs a unit | `interface already has a cable, on line 4` |
| A fibre cable never ends on a copper RJ-45 port (`*base-t`) | `a fibre cable (smf-os2) cannot end on a copper RJ-45 port (1000base-t)` |
| Clusters: type and site exist. Hosts: a defined device at its cluster's site, in one cluster only. VMs: site, cluster, platform exist; at the cluster's site; names unique; vCPUs ≥ 0.01, memory and disk whole MB | `is at site 'FR-PAR-BO1', but cluster 'DC1-CLUSTER' is at site 'FR-PAR-DC1'` |
| VM addresses: a real address with a prefix length; the VM and VRF exist; unique per VRF; not an IPv4 network or broadcast address; inside a prefix of the VM's site in that VRF, with its length | `sits in 10.1.51.0/24, so it needs /24` |
| Wireless LANs: SSID 1–32 characters and unique; NetBox's status, auth type and cipher choices; group and tenant exist; the VLAN is found by name, so that name must be in exactly one VLAN group; an open network has no cipher | `an open network has no encryption; use auto or leave it blank` |
| Config contexts: valid JSON in NetBox's shape (unknown keys refused); names unique; regions exist; no credential-like keys; `dns` and `syslog` are lists of IP addresses | `looks like a credential; keep secrets out of the source of truth` |
| Contacts: names unique, email format. Assignments: site, contact and role exist; a contact holds a role at a site once; one primary contact per role per site | `site 'FR-PAR-DC1' already has a primary 'Technical Lead', on line 2` |
| Only one tenants / site groups file | `more than one tenant file; keep only one` |

Design choices:

- **Offline:** it reads files only, so it runs in CI on every pull request with no NetBox.
- **Reports everything at once** instead of stopping at the first problem.
- **No cascades:** if a file is missing, references to it are skipped and reported once.
- **References use names, not IDs**, because IDs only exist after a load.

Its first run found **49 errors**: 13 parent regions (for example *United States*, *Europe*,
*Asia Pacific*) were used but never defined, and tenants and site groups had no file at all.
Those were fixed in a separate data change, and CI now runs the validator on every push.

## Load into NetBox: `plan` and `apply`

```bash
cp .env.example .env               # then set NETBOX_URL and NETBOX_TOKEN (needs write permission)
netbox-sot plan                    # what would change; only reads from NetBox
netbox-sot plan -v                 # ... and list every object to create
netbox-sot apply                   # shows the plan, asks, then creates and updates
netbox-sot apply --yes             # no question (CI)
netbox-sot plan --detailed-exitcode   # exit 0 = NetBox matches data/, 2 = changes pending
```

Both commands run the validator first and stop before any API call if the data has errors.
The loader covers every file, `00_` → `30_`: tenants, site groups, regions, manufacturers,
device roles, platforms, sites, VLAN groups, locations, rack roles, rack types, racks,
providers, circuit types, provider accounts, provider networks, circuits, VRFs, IPAM roles,
VLANs, prefixes, device types with all their component templates (console ports, power
ports, power outlets, interfaces, module bays), devices, ESXi hosts, power panels, power
feeds, PDUs, port channels, cables, cluster types, clusters (with their ESXi hosts), virtual
machines, their interfaces and IP addresses, WLAN groups, wireless LANs, config contexts,
contact roles, contacts and their site assignments (3,289 rows).

How it works:

- **Ensure, never delete.** Each row is matched to a NetBox object by its natural key: its
  name; site + name for locations, racks and power panels; provider + name for accounts and
  provider networks; provider + circuit ID for circuits; VLAN group + VID for VLANs; VRF +
  network for prefixes; manufacturer + model for device types; device type + name for
  component templates; site + panel + name for power feeds; device + name for interfaces;
  the two ends, in either order, for cables; VM + name for VM interfaces; VRF + address
  without its mask for IP addresses; SSID for wireless LANs; object + contact + role for
  contact assignments; the model for rack types. A site
  prefix's VLAN is its VID in the site's VLAN group, and its site becomes NetBox's scope
  (`scope_type` / `scope_id`). Missing objects are
  created; objects whose fields differ are updated, sending only the fields that differ;
  everything else is left alone. Objects that exist only in NetBox are never touched.
- **Names in, IDs out.** References stay names in the data and become IDs only when a request
  is sent. `plan` shows names, and marks a reference to an object it has yet to create `(new)`.
- **Few requests.** Each endpoint is listed once; creates and updates go in batches of 100.
  Parents are created in an earlier batch than their children (regions, site groups, locations).
- **Templates before devices.** NetBox copies a device type's component templates onto a
  device only when the device is created, so every template from the YAML files is loaded
  before the first device. A template added later never reaches devices that already exist.
  `plan` knows this too: a port that NetBox will create with its device (such as a LAG member)
  shows as an update, which is what `apply` will do.
- **A cable is its two ends.** The ends are sent only when the cable is created; status, type,
  colour, length and description are kept in step. A cable with other ends is another cable.
- **Some files only set a field.** `24_` puts existing ESXi hosts into their cluster, and each
  VM's address becomes its primary IPv4 once it sits on the VM's `eth0` (NetBox's rule). These
  rows never create anything; a VM with several IPv4 addresses gets no primary, so people choose.
- **Config contexts are managed whole.** Each `29_config_context_*.json` file is one context.
  Its `data` is compared as a whole, so a key added in NetBox by hand is removed on the next
  `apply`; its regions are compared as a set, in any order.
- **Safe to re-run.** If a request fails, the files before it stay loaded; the next run picks
  up where it stopped. A run right after a successful `apply` reports zero changes.
- **Traceable.** Every write carries the changelog message `netbox-sot apply` (NetBox 4.4+).

Settings come from the environment or `.env` (git-ignored): `NETBOX_URL`, `NETBOX_TOKEN`,
and `NETBOX_VERIFY_TLS=false` for a lab NetBox with a self-signed certificate. NetBox 4.2 or
newer is required.

## Repository layout

```
data/                      ordered dataset: the single input
src/netbox_sot_bootstrap/  models.py (row schemas) · validate.py (checks) · cli.py
                           engine.py (plan/apply) · specs.py (file → endpoint) · netbox.py (API)
tests/                     pytest, offline by default; test_integration.py needs a live NetBox
ci/                        netbox-docker override for the integration job
docs/                      dataset background

.github/workflows/ci.yml   lint, type-check, tests, integration, secret scan
```

## Development

Linux / WSL:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install                         # ruff, gitleaks, hygiene hooks on every commit
pytest
```

Windows (PowerShell):

```powershell
py -3 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\pre-commit install
.venv\Scripts\pytest
```

Credentials come only from the environment. Copy `.env.example` to `.env`, which git ignores.

The integration tests (`tests/test_integration.py`) load the synthetic dataset into the NetBox
in `NETBOX_URL`. They run only when `NETBOX_SOT_INTEGRATION=1` is set, and they refuse any
NetBox that already has sites, so they never write into a NetBox that holds real data. CI
gives them an empty NetBox with generated credentials (`ci/netbox-docker.override.yml`).

## CI

| Job | What it enforces |
|---|---|
| `lint` | `ruff check`, `ruff format --check`, `mypy --strict` on `src/` |
| `test` | `pytest` on Python 3.11 and 3.12 |
| `validate data` | `netbox-sot validate`: any data error fails the build |
| `integration` | NetBox 4.6 and 4.7 from netbox-docker: full `apply`, one object per row, then `plan` and `apply` again find zero changes |
| `secrets` | gitleaks scan of the working tree |

## Limitations

- **Never deletes.** An object removed from `data/` stays in NetBox; remove it by hand.
- **Circuits have no terminations** yet, so they are not tied to a site.
- **Templates reach new devices only.** NetBox copies a device type's component templates when
  a device is created, so a template added later is not added to existing devices.
- **Only the fields a file sets are managed.** Tags, custom fields, comments and any column a
  file leaves out are left as they are in NetBox.
- **NetBox 4.2 or newer** (scope fields); CI tests 4.6 and 4.7.

## Roadmap

- [x] Dataset restructured into ordered `data/` files
- [x] Tooling: packaging, lint, type-check, tests, pre-commit, CI, secret scanning
- [x] Offline validator for regions, sites, locations: row schemas + reference resolution
- [x] First files self-contained (regions tree, tenants, site groups); CI fails on bad data
- [x] Validator covers racks: rack roles and rack types defined, Panduit added to manufacturers
- [x] Validator covers circuits: circuit types defined; 4 providers and their accounts added
- [x] Validator covers VLANs and prefixes: VRFs and roles defined; prefixes name their site
- [x] Validator covers devices: device types as YAML, rack fit and unit clashes checked
- [x] Validator covers power: panels, feeds and PDUs; PDUs moved to the APC AP8865 to match their feeds
- [x] Validator covers port channels and cables; ESX hosts gained 25G ports so fibre meets fibre
- [x] Validator covers virtualization: cluster types, cluster sites, guest-OS platforms, explicit VM addresses
- [x] Validator covers wireless: WLAN groups and wireless LANs (no data changes needed)
- [x] Validator covers config contexts and contacts: every file in `data/` is now checked
- [x] Loader engine: ensure/upsert, dry-run `plan`, per-file change summary; covers `00_` → `08_`
- [x] Loader covers circuits and IPAM (`09_` → `15_`)
- [x] Loader covers device types (all component templates), devices and power (`16_` → `20_`)
- [x] Loader covers port channels and cables (`21_`, `22_`)
- [x] Loader covers virtualization: clusters, hosts, VMs, VM interfaces and addresses (`22a_` → `26_`)
- [x] Loader covers wireless, config contexts and contacts (`27_` → `30_`): every file loads
- [x] Integration CI against netbox-docker (NetBox 4.6 + 4.7): load, count, re-run = zero changes
- [x] CLI complete: `validate` · `plan` · `apply` over every file, `--version`; `legacy/` retired
- [x] v1.0.0 released

## History

Before v1.0.0, `legacy/` held the first-generation scripts and a smaller, superseded dataset.
The validator and loader replaced them, so they were removed; the last version is at
[`c79d846/legacy`](https://github.com/DadaKhalandar26/netbox-sot-bootstrap/tree/c79d846/legacy).

## License

Apache-2.0
