# Leadgen Commands Reference

All commands can be run from **Git Bash** (`MINGW64`) or **PowerShell**.

---

## 1. Visual Dashboard (Vite + React UI)

Browse all `.xlsx` files in `D:\leadgen\data\exports\`, inspect eligible/excluded leads, edit templates or customize with Gemini, and manually send via Gmail:

```bash
# Git Bash (from /d/leadgen)
./dashboard.sh
```

```powershell
# PowerShell
D:\leadgen\dashboard.ps1
```

Then open `http://localhost:5173` in your browser.

---

## 2. Daily Exhaustion-Aware Lead Rotation (`./daily.sh`)

Runs with `--limit 200 --enrich-cap 50 --exclude-seen`, rotates categories daily (`rotation.json`), and automatically falls back across `osm <-> overture` -> `next city` -> `next vertical` when a pool runs dry:

```bash
# Run today's rotated batch
./daily.sh

# Preview today's planned slot without running
./daily.sh --dry-run

# Run today's batch and preview cold emails (dry-run)
./daily.sh --mail

# Run today's batch and send via Gmail
./daily.sh --mail --send
```

PowerShell equivalent: `D:\leadgen\daily.ps1`

---

## 3. Cold Email Outreach (`./mail.sh`)

Reads any `.xlsx` (auto-pairing with `*_crm.csv`), excludes non-commercial categories & big chains/giants (`data/exclude_brands.txt`), and skips already-sent addresses (`data/sent_log.csv`).

### Gmail Setup (`D:\leadgen\.env`)

1. Enable **2-Step Verification** on your Google account.
2. Generate a **16-character App Password** at `https://myaccount.google.com/apppasswords`.
3. Copy `D:\leadgen\.env.example` to `D:\leadgen\.env` and fill in:
   - `GMAIL_USER=your.name@gmail.com`
   - `GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx`
   - `SENDER_NAME=Your Name`
   - Optional: `GEMINI_API_KEY=...` (for `--use-gemini` / UI customization)

### Mail Commands

```bash
# Dry-run preview (sends nothing)
./mail.sh --input data/exports/vadodara_leads.xlsx

# Preview with Gemini-customized copy
./mail.sh --input data/exports/vadodara_leads.xlsx --limit 5 --use-gemini

# Send 1 test email to your own inbox
./mail.sh --input data/exports/vadodara_leads.xlsx --limit 1 --test-to your.name@gmail.com --send

# Send up to 10 Tier-A emails via Gmail (15s delay between sends)
./mail.sh --input data/exports/vadodara_leads.xlsx --tier A --limit 10 --delay 15 --send
```

PowerShell equivalent: `D:\leadgen\mail.ps1 --input D:\leadgen\data\exports\vadodara_leads.xlsx`

---

## 4. Direct Single-Batch Generation (`./generate.sh` / `generate.ps1`)

```bash
# Fast Vadodara restaurants batch via OpenStreetMap (~45-60s)
./generate.sh --vertical restaurants --limit 50 --name vadodara_food --sources osm

# Default Vadodara web_design batch
./generate.sh --limit 50 --name vadodara_leads
```

See [categories.md](file:///D:/leadgen/categories.md) for all 20 verticals and category keywords.
