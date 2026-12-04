# Teaser (60–90 s)

Goal: show the result first (a second run changes nothing), then how it gets there, in about
75 seconds. Record the shots from [the walkthrough](walkthrough.md) once and cut both videos
from the same footage. Setup and safety: [README.md](README.md).

## Script and shot list

| Time | Shot (screen) | On-screen command or text | Voiceover |
|---|---|---|---|
| 0:00–0:06 | Terminal, the second run already finished | `netbox-sot plan --detailed-exitcode` → `Plan: 0 to create, 0 to update, 3289 unchanged.` | "This is the second run. Three thousand two hundred and eighty-nine rows, and nothing left to change." |
| 0:06–0:16 | VS Code, scroll the `data/` folder from `00_` to `30_` | Title card: **NetBox Source of Truth, loaded from Git** | "Onboarding NetBox usually means importing CSV files by hand, in the right order. One typo fails a batch halfway, and a re-run creates duplicates." |
| 0:16–0:30 | Terminal, the typo demo | `netbox-sot validate` → the table row `error │ 05_sites.csv:2 │ region │ Chicgo │ region is not defined in 01_regions.csv` | "So the data is validated offline first. Every problem at once, with the file, the line and the column. Its first run found forty-nine errors in my own data." |
| 0:30–0:42 | Terminal | `netbox-sot plan` → `planning against http://localhost:8000` … `Plan: 3163 to create, 126 to update, 0 unchanged.` | "plan reads NetBox and shows every change by name, before anything is written." |
| 0:42–0:58 | Terminal, sped up, label **"sped up"** | `netbox-sot apply` → per-file lines → `Applied: 3163 created, 126 updated, 0 unchanged.` | "apply asks first, then loads it all in order: regions, sites, racks, devices, cables, VMs. It updates only what differs, and it never deletes." |
| 0:58–1:08 | Browser, the GitHub Actions run, all jobs green | Zoom on `integration (NetBox 4.6)` and `integration (NetBox 4.7)` | "And CI proves it on every pull request: a throwaway NetBox 4.6 and 4.7, the whole dataset, and a second run with zero changes." |
| 1:08–1:15 | End card | `github.com/DadaKhalandar26/netbox-sot-bootstrap` · "Full walkthrough on the channel" | "The code and the full walkthrough are linked below." |

The typo demo, `plan` and `apply` must come from a real take in the order of the walkthrough
(the stop check first). The first shot is the walkthrough's second run.

## On-screen commands, in recording order

```powershell
netbox-sot validate                      # after the typo is in 05_sites.csv (see walkthrough)
git checkout -- data                     # undo the typo
netbox-sot plan                          # STOP CHECK: localhost, 0 unchanged
netbox-sot apply                         # answer y
netbox-sot plan --detailed-exitcode      # the second run
```

## YouTube

- **Title:** `3,289 NetBox objects from Git. Second run: 0 changes.`
- **Description:**

  ```text
  netbox-sot-bootstrap loads a complete, fictional global-enterprise NetBox Source of Truth from
  version-controlled files: 3,289 rows. The data is validated offline before anything touches the
  API, plan shows each change by name, and every re-run is idempotent. CI loads everything into a
  throwaway NetBox 4.6 and 4.7 on every pull request and proves a second run changes nothing.

  Lab project with a fictional dataset, recorded against a throwaway NetBox (netbox-docker).

  Code: https://github.com/DadaKhalandar26/netbox-sot-bootstrap
  Release v1.0.0: https://github.com/DadaKhalandar26/netbox-sot-bootstrap/releases/tag/v1.0.0
  Full walkthrough: <link to the walkthrough>
  Case study: https://bsdadakhalandar.com/work/netbox-sot-bootstrap

  #NetBox #NetworkAutomation #NetDevOps
  ```

- **Tags:** netbox, netbox automation, network automation, netdevops, source of truth, python,
  pynetbox, infrastructure as code, idempotent, github actions, netbox-docker, ipam, dcim
- **Thumbnail text:** `3,289 ROWS → 0 CHANGES` (second line, smaller: `NetBox from Git`).
  Dark background `#08090C`, white text, one accent colour `#38BDF8` for the arrow.

Add the case-study link only once the site is live in production; until then leave that line out.
