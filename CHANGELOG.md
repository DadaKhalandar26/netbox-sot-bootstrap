# Changelog

## v1.0.0 (2026-12-04)

The first complete release: every data file is validated offline and loaded idempotently,
and CI proves it against a real NetBox on every pull request.

### Dataset
- A fictional global enterprise in 43 ordered CSV and JSON files plus 14 device-type YAML
  files: 148 regions, 59 sites, 252 locations, 264 racks, 369 devices and 24 PDUs,
  73 circuits, 362 VLANs and 386 prefixes, 48 cables, 6 vSphere clusters with 60 VMs,
  159 wireless LANs, 4 config contexts and 124 site contact assignments.
- Names everywhere, never NetBox IDs. No credentials: the validator rejects
  credential-like config-context keys.

### `netbox-sot validate`
- Checks every file offline: schemas and NetBox choices, uniqueness, references in load
  order, rack fit and unit clashes, power feeds, port channels and cables, prefixes inside
  their containers, VM addresses inside their site's prefixes, wireless and contacts.
- Reports every problem at once, with file, line and column.

### `netbox-sot plan` / `apply`
- Ensure, never delete: each row is matched by its natural key, created if missing, and
  updated with only the fields that differ.
- `plan` is read-only and shows changes by name; `--detailed-exitcode` exits 2 when there are
  changes. `apply` shows the plan and asks first (`--yes` for CI).
- Both run the validator first: bad data never reaches the API.
- Handles NetBox's own behaviour: template components created with a device, cables keyed by
  their two ends, primary IPs set after the address is assigned, config-context data managed
  whole.
- Every write carries the changelog message `netbox-sot apply`.
- `netbox-sot --version`.

### CI
- Lint (ruff, mypy strict), tests on Python 3.11 and 3.12, data validation, gitleaks.
- Integration: a throwaway NetBox 4.6 and 4.7 from netbox-docker; full `apply`, one object
  per row, and a second run with zero changes.

### Removed
- `legacy/`: the first-generation scripts and dataset, replaced by the validator and loader.
