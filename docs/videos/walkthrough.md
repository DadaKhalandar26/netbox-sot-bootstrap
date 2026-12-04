# Walkthrough (8–12 min)

Goal: show the whole flow on a real, empty NetBox: the problem, the dataset, `validate`
catching errors, `plan`, `apply`, a second run with zero changes, a hand edit being put back,
and the CI job that proves it on every pull request. Setup and safety: [README.md](README.md).

Target length about 10 minutes. Timings below are targets; the real chapter times come from
the final edit.

## Before you press record

1. NetBox is up, the clean clone is active, `NETBOX_URL` and `NETBOX_TOKEN` are set, and
   `Test-Path .env` printed `False` ([README.md](README.md), section 2).
2. You are logged in to `http://localhost:8000` in the browser.
3. Browser tabs, in order: NetBox (localhost), the GitHub repo, the release v1.0.0 page, the
   Actions run of the v1.0.0 merge (`ci` on `main`, 4 Dec 2026), the README's CI table.
4. VS Code has `D:\recording\netbox-sot-bootstrap` open, with `data/05_sites.csv` in a tab.
5. Terminal: `Clear-Host`, prompt `PS> `.

## Chapters, shots and voiceover

### 00:00 · The result first (≈40 s)

- **Shot:** cold open on the end of chapter 6: the second `plan` with
  `Plan: 0 to create, 0 to update, 3289 unchanged.`
- **Voiceover:** "Three thousand two hundred and eighty-nine NetBox objects, loaded from files
  in Git. This is the second run, and it finds nothing to change. In the next ten minutes I'll
  show how that works, on an empty NetBox, from the first validation to the CI job that proves
  it on every pull request. Everything here is a lab project with a fictional dataset."

### 00:40 · The problem (≈60 s)

- **Shot:** title card, then the NetBox UI: empty Sites list.
- **Voiceover:** "Adopting NetBox starts with a data-onboarding project: thousands of objects
  that reference each other, region to site to location to rack to device to cable. Usually
  they're imported by hand through CSV uploads, in the right order. One typo in a parent name
  fails a batch halfway, a re-run creates duplicates, and nobody can say whether the database
  still matches the files."

### 01:40 · The dataset and the load order (≈90 s)

- **Shot:** VS Code, the `data/` folder sorted by name. Open, in turn:
  1. `01_regions.csv` (parents defined above children),
  2. `05_sites.csv` (region, group and tenant by **name**),
  3. one file under `device_types/` (community devicetype-library YAML),
  4. one `29_config_context_*.json` (DNS, NTP and syslog per region).
- **Voiceover:** "The whole enterprise lives in this folder: 43 ordered CSV and JSON files plus
  14 device-type YAML files, 3,289 rows. 148 regions, 59 sites, 264 racks, 369 devices, 362
  VLANs, 386 prefixes, 60 VMs, and four regional config contexts. The number in front of each
  file is the load order: a file only references objects from lower numbers. Every reference is
  a name, never a NetBox ID, and there are no credentials in here."

### 03:10 · validate: errors before the first API call (≈90 s)

- **Shot 1:** VS Code, `05_sites.csv` line 2: change the region `Chicago` to `Chicgo`, save.
- **Shot 2:** terminal:

  ```powershell
  netbox-sot validate
  ```

  Expected: every file is `checked`, then one table row
  `error │ 05_sites.csv:2 │ region │ Chicgo │ region is not defined in 01_regions.csv`
  and `1 error(s), 0 warning(s)`.

- **Shot 3:** undo it and validate again:

  ```powershell
  git checkout -- data
  netbox-sot validate
  ```

  Expected: `0 error(s), 0 warning(s)`.

- **Voiceover:** "Before anything touches NetBox, validate checks every file offline: schemas,
  NetBox's own choices, uniqueness, references in load order, rack space, power, cables,
  prefixes, VM addresses, wireless and contacts. It reports every problem at once, with the
  file, the line and the column. When I first ran it on this data it found forty-nine errors:
  thirteen parent regions that were used but never defined, and no tenants or site-groups file
  at all. Those were fixed, and CI runs this check on every push."

### 04:40 · plan against an empty NetBox (≈60 s)

- **Shot:** terminal. **This is the stop check** ([README.md](README.md), rule 4).

  ```powershell
  netbox-sot plan
  ```

  Expected: `planning against http://localhost:8000`, the update lines and the per-file table,
  then `Plan: 3163 to create, 126 to update, 0 unchanged.` Scroll up through the table once.

- **Voiceover:** "plan only reads. It matches each row to NetBox by its natural key, a name, or
  site plus name, or the two ends of a cable, and shows every change by name. On an empty NetBox
  that's 3,163 objects to create. The 126 updates are things NetBox creates itself: LAG member
  ports that come with each device, hosts joining their clusters, and VM primary IPs, which can
  only be set once the address exists."

### 05:40 · apply (≈70 s, sped up)

- **Shot:** terminal; label **"sped up"** while it runs.

  ```powershell
  netbox-sot apply
  ```

  It prints the plan again and asks `Apply these changes to http://localhost:8000?`: check the
  URL on screen, then type `y`. It ends with
  `Applied: 3163 created, 126 updated, 0 unchanged.`

- **Shot:** NetBox UI: Sites (59), a rack elevation, a device's interfaces, one VM.
- **Voiceover:** "apply shows the same plan and asks first. Then it loads every file in order:
  creates what's missing, updates only the fields that differ, and never deletes anything.
  Device-type templates load before the first device, because NetBox copies them only when a
  device is created. Every write carries the changelog message 'netbox-sot apply'."

### 06:50 · The second run: zero changes (≈40 s)

- **Shot:** terminal:

  ```powershell
  netbox-sot plan --detailed-exitcode
  $LASTEXITCODE
  ```

  Expected: `Plan: 0 to create, 0 to update, 3289 unchanged.` and `0`.

- **Voiceover:** "Now the important part: run it again. Zero to create, zero to update, all
  3,289 unchanged. With detailed-exitcode, plan exits 0 when NetBox matches the files and 2 when
  something would change, so it works as a check in a pipeline."

### 07:30 · A hand edit, put back (≈70 s)

- **Shot 1:** NetBox UI: open site `US-CHI-DC1`, edit its description to `Edited by hand`, save.
- **Shot 2:** terminal:

  ```powershell
  netbox-sot plan
  ```

  Expected: an update line `~ 05_sites.csv:2 US-CHI-DC1` with
  `description: Edited by hand -> Chicago Primary Data Center 1`, and
  `Plan: 0 to create, 1 to update, 3288 unchanged.`

- **Shot 3:** `netbox-sot apply`, answer `y`. Then the site's **Changelog** tab in NetBox: the
  hand edit, and the fix with the message `netbox-sot apply`.
- **Voiceover:** "Someone edits NetBox by hand. plan finds exactly that one field, by name, and
  apply sends only that field back. Objects that exist only in NetBox are never touched, and the
  changelog shows which change came from the tool."

### 08:40 · CI: a throwaway NetBox on every pull request (≈60 s)

- **Shot:** browser: the v1.0.0 Actions run, all jobs green. Open `integration (NetBox 4.7)`,
  expand **Load, count and re-run** (5 passed) and **The CLI finds nothing left to change**
  (`Plan: 0 to create, 0 to update, 3289 unchanged.`). Do not expand the environment block at
  the top of a step.
- **Voiceover:** "Every pull request runs ruff and strict mypy, 408 unit tests on Python 3.11
  and 3.12, the data validation, and a gitleaks secret scan. The integration job starts a
  throwaway NetBox 4.6 and 4.7 with netbox-docker, loads all 3,289 rows in about four to five
  minutes, checks one object per row, checks that plan matched apply, and proves the second run
  finds nothing to do."

### 09:40 · Limits and what's next (≈40 s)

- **Shot:** README, the Limitations section; then the end card with the repo URL.
- **Voiceover:** "Honest limits: it never deletes, circuits have no terminations yet, templates
  reach new devices only, and only the fields a file sets are managed. It needs NetBox 4.2 or
  newer. Next, this source of truth feeds the rest of my lab: Ansible and AWX dynamic
  inventory, Nornir, and a cabling audit. The code and the v1.0.0 release are linked below."

## YouTube

- **Title:** `NetBox Source of Truth from Git: validate, plan, apply, and prove 0 changes`
- **Description** (fill in the real chapter times from the edit; YouTube needs the first one at
  `0:00`, at least three, each at least 10 seconds long):

  ```text
  A walkthrough of netbox-sot-bootstrap: it loads a complete, fictional global-enterprise NetBox
  Source of Truth (3,289 rows) from version-controlled files. The data is validated offline
  before anything touches the API, plan shows each change by name, apply updates only what
  differs and never deletes, and CI proves on every pull request that a second run changes
  nothing, on NetBox 4.6 and 4.7.

  Lab project with a fictional dataset, recorded against a throwaway NetBox (netbox-docker).

  Code: https://github.com/DadaKhalandar26/netbox-sot-bootstrap
  Release v1.0.0: https://github.com/DadaKhalandar26/netbox-sot-bootstrap/releases/tag/v1.0.0
  Case study: https://bsdadakhalandar.com/work/netbox-sot-bootstrap

  Chapters
  0:00 The result first
  0:40 The problem
  1:40 The dataset and the load order
  3:10 validate: errors before the first API call
  4:40 plan against an empty NetBox
  5:40 apply
  6:50 The second run: zero changes
  7:30 A hand edit, put back
  8:40 CI: a throwaway NetBox on every pull request
  9:40 Limits and what's next

  Open to discussions and collaborations on network automation.

  #NetBox #NetworkAutomation #NetDevOps
  ```

- **Tags:** netbox, netbox tutorial, netbox automation, network automation, netdevops, source of
  truth, network source of truth, python, pynetbox, infrastructure as code, idempotent, github
  actions, ci cd, netbox-docker, ipam, dcim, network engineer
- **Thumbnail text:** `NETBOX FROM GIT` (top), `3,289 → 0 CHANGES` (large). Dark background
  `#08090C`, white text, accent `#38BDF8` on the arrow only. Optional: a crop of the
  `0 to create, 0 to update, 3289 unchanged` line.

Add the case-study link only once the site is live in production; until then leave that line out.

## Add it to the case study

After uploading, send the video URL, its exact length and the final chapter times. The case
study's `youtube` field (`src/types/content.ts` → `ProjectVideo`) takes:

- `url`: the YouTube link, any form (watch, youtu.be, shorts)
- `title`: the video title
- `duration`: for example `10:12`
- `chapters`: one `{ t, s, label }` per chapter, for example
  `{ t: '03:10', s: 190, label: 'validate: errors before the first API call' }`

It goes into the portfolio's `src/data/seed.ts` (the source of truth for `pnpm db:sync-content`)
and, once deployed, the same values in **/admin → Work → this project → 04 YouTube demo**.
Adding it only in the admin would be overwritten by the next content sync.
