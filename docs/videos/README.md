# Videos: plan, safety and recording setup

Two videos present this project on YouTube and on the portfolio case study:

| Video | Length | Where it goes | Script |
|---|---|---|---|
| Teaser | 60–90 s, 16:9 | YouTube, LinkedIn | [teaser.md](teaser.md) |
| Walkthrough | 8–12 min, 16:9, with chapters | YouTube, embedded in the case study | [walkthrough.md](walkthrough.md) |

Both use only facts from the [README](../../README.md) and real output recorded on the day.
Narration is a voiceover; there is no face cam.

## 1. Safety rules (read before every recording)

1. **Record against a throwaway NetBox only**: netbox-docker on this PC, `http://localhost:8000`.
   Never the lab NetBox (`192.168.29.24`), which holds the real Cisco IOL lab.
2. **Record from a separate, clean clone** (`D:\recording\netbox-sot-bootstrap`). Your everyday
   clone has a `.env` that points at the lab NetBox. The tool reads `.env` from the current
   folder, so a clone without one is the safe place. Check it before you start:
   `Test-Path .env` must print `False`.
3. **Set the URL and token off camera**, in the PowerShell window you record, then `Clear-Host`.
   Environment variables win over any `.env`.
4. **The stop check.** The first `netbox-sot plan` on camera must print both
   - `planning against http://localhost:8000`
   - `Plan: 3163 to create, 126 to update, 0 unchanged.`

   Anything else (another URL, or any "unchanged" above 0) means this is not an empty
   throwaway NetBox: stop recording and do not run `apply`.
5. **Never show a secret.** Do not run `Get-ChildItem env:`, `$env:NETBOX_TOKEN`,
   `Get-Content .env` or `docker compose config` (it prints the generated secrets) on camera.
   Log in to the NetBox web UI before you press record.
6. **Privacy.** Turn on Do Not Disturb, close other browser tabs (especially the lab NetBox),
   hide the bookmarks bar, and use Window Capture rather than Display Capture.

## 2. Start a throwaway NetBox (PowerShell, Docker Desktop running)

These are the same versions and the same override file the CI integration job uses.

1. Make a recording folder and get both repositories:

   ```powershell
   New-Item -ItemType Directory -Force D:\recording
   Set-Location D:\recording
   git clone -b 5.1.2 --depth 1 https://github.com/netbox-community/netbox-docker.git
   git clone https://github.com/DadaKhalandar26/netbox-sot-bootstrap.git
   ```

   `5.1.2` is NetBox 4.7. For NetBox 4.6 use `5.0.2`.

2. Generate throwaway credentials in this PowerShell window (nothing is printed):

   ```powershell
   function New-Hex([int]$n) { $b = New-Object byte[] $n; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') }) }
   $env:NB_API_KEY = New-Hex 6
   $env:NB_API_TOKEN = New-Hex 20
   $env:NB_PEPPER = New-Hex 32
   $env:NB_PASSWORD = New-Hex 16
   ```

3. Start NetBox. The first start runs every database migration and can take several minutes:

   ```powershell
   Set-Location D:\recording\netbox-docker
   docker compose -f docker-compose.yml -f ..\netbox-sot-bootstrap\ci\netbox-docker.override.yml up --detach --wait --wait-timeout 600
   ```

4. Install the tool in the clean clone and point it at the throwaway NetBox:

   ```powershell
   Set-Location D:\recording\netbox-sot-bootstrap
   Test-Path .env
   py -3 -m venv .venv
   .venv\Scripts\python -m pip install -e .
   Set-ExecutionPolicy -Scope Process Bypass
   .venv\Scripts\Activate.ps1
   $env:NETBOX_URL = "http://localhost:8000"
   $env:NETBOX_TOKEN = "nbt_$($env:NB_API_KEY).$($env:NB_API_TOKEN)"
   ```

   `Test-Path .env` must print `False`. The execution-policy change lasts only for this window.

5. Check the token works, printing only the version:

   ```powershell
   (Invoke-RestMethod -Uri "$env:NETBOX_URL/api/status/" -Headers @{ Authorization = "Bearer $env:NETBOX_TOKEN" }).'netbox-version'
   ```

6. For the web UI (user `admin`), copy the password to the clipboard without printing it:
   `Set-Clipboard $env:NB_PASSWORD`. Log in at `http://localhost:8000` before recording.

7. Short prompt for clean shots, then clear the screen:

   ```powershell
   function prompt { "PS> " }
   Clear-Host
   ```

**Another take** needs an empty NetBox again. Stop and delete it, then repeat step 3 in the same
window, because the credentials live only in that window:

```powershell
Set-Location D:\recording\netbox-docker
docker compose -f docker-compose.yml -f ..\netbox-sot-bootstrap\ci\netbox-docker.override.yml down --volumes
```

**When you are finished**, run the same `down --volumes` command. Nothing of the throwaway
NetBox is kept.

## 3. OBS Studio settings (1080p)

1. **Settings → Video:** Base and Output resolution `1920x1080`, 30 FPS. Terminal text does not
   need 60.
2. **Settings → Output → Recording** (Output Mode: Advanced):
   - Recording format **MKV** (a crash does not lose the file). Afterwards use
     **File → Remux Recordings** to get an MP4 for the editor and YouTube.
   - Encoder: the hardware one if offered (NVIDIA NVENC, AMD or Intel QuickSync), else x264.
   - Rate control **CQP** at 18–20 (or CRF 18 with x264): sharp text matters more than file size.
3. **Settings → Audio:** sample rate 48 kHz. Disable Desktop Audio, keep only the microphone.
4. **Mic filters** (right-click the mic → Filters), in this order: Noise Suppression (RNNoise),
   Compressor (default), Limiter at −1 dB.
5. **Sources:** one scene per window, each a **Window Capture**: Windows Terminal, VS Code,
   the browser. Switching scenes is cleaner than moving windows on camera.
6. Record the voiceover separately if that is easier: record the screen with the script open
   beside you, then narrate over the edit.

## 4. Terminal and window layout

- **Windows Terminal**, maximised on a 1920×1080 screen (or set the display to 1080p while
  recording). Font **Cascadia Mono** or **JetBrains Mono**, size **20–22**: readable on a phone,
  and still about 100 columns wide so the Rich tables do not wrap. Dark theme, no transparency.
- **VS Code**: Zen Mode (`Ctrl+K Z`), editor font 18–20, zoom in once (`Ctrl+=`). Hide the
  minimap. Open only the `data/` folder.
- **Browser**: zoom 125–150 %, one tab per page you need (NetBox UI on localhost, the GitHub
  repo, the Actions run, the release). No bookmarks bar.
- **Windows**: Do Not Disturb on, taskbar set to auto-hide, desktop icons hidden.

## 5. Editing notes

- `apply` takes about 4–5 minutes in CI and may take longer on a laptop. Speed it up in the
  edit and show the text **"sped up"** on screen while it plays.
- Keep real output. If a long table is cut, show that it is cut (a jump cut or a "…" card),
  never edited text.
- Burn in nothing secret: re-watch the final export for the URL bar, the terminal and
  notifications before uploading.
- After uploading, add the walkthrough to the case study (see the end of
  [walkthrough.md](walkthrough.md)).
