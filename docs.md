# Leadgen Commands Reference

All commands can be run from **Git Bash** (`MINGW64`) or **PowerShell**.

---

## 1. Git Bash (`MINGW64`) — One-Command Runner (`./generate.sh`)

From `/d/leadgen`:

```bash
# Default run (Vadodara, Gujarat, India | web_design vertical)
./generate.sh

# With limit and custom filename
./generate.sh --limit 50 --name vadodara_leads

# Custom city, vertical, or extra flags
./generate.sh --market "Surat, Gujarat, India" --limit 50 --name surat_leads --strict
```

---

## 2. PowerShell — One-Command Runner (`generate.ps1`)

Generates `.xlsx`, `_crm.csv`, and `.json` files in `D:\leadgen\data\exports\`.

```powershell
# Default run (Vadodara, Gujarat, India | web_design vertical)
D:\leadgen\generate.ps1
```

### Common Options

```powershell
# Custom city / market
D:\leadgen\generate.ps1 -Market "Surat, Gujarat, India"

# Custom output filename stem (writes surat_web.xlsx, surat_web_crm.csv, surat_web.json)
D:\leadgen\generate.ps1 -Market "Surat, Gujarat, India" -Name surat_web

# Cap number of businesses collected
D:\leadgen\generate.ps1 -Market "Vadodara, Gujarat, India" -Limit 50

# Filter by specific business categories
D:\leadgen\generate.ps1 -Market "Vadodara, Gujarat, India" -Category restaurant clinic salon -Limit 40

# Use a different vertical (run `leadgen.exe --list` to see all 20 verticals)
D:\leadgen\generate.ps1 -Market "Vadodara, Gujarat, India" -Vertical restaurants -Limit 50

# Pass extra leadgen flags (e.g., --strict, --no-enrich, --exclude-seen)
D:\leadgen\generate.ps1 -Market "Vadodara, Gujarat, India" -Limit 50 --strict --exclude-seen
```

---

## 2. Direct `leadgen.exe` CLI Commands

### List Verticals & Saved Markets

```powershell
# List all available verticals
D:\leadgen\.venv\Scripts\leadgen.exe --list

# List saved named markets
D:\leadgen\.venv\Scripts\leadgen.exe --list-markets
```

### Run Offline Demo

```powershell
# Run full pipeline on bundled sample data (no internet required)
D:\leadgen\.venv\Scripts\leadgen.exe --demo --out D:\leadgen\data\exports\demo_run
```

### Custom Pipeline Runs

```powershell
# Full run with JSON + XLSX + CRM CSV output
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --out D:\leadgen\data\exports\vadodara_leads --format json

# Dry run (collect + dedupe counts only, no enrichment or export)
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --count

# Skip website enrichment (faster)
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --no-enrich --limit 100 --out D:\leadgen\data\exports\vadodara_fast

# Deep contact extraction + strict qualification + skip previously exported leads
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --deep-contacts --strict --exclude-seen --out D:\leadgen\data\exports\vadodara_strict

# Choose specific data sources (e.g., osm, overture, foursquare, wikidata)
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --sources osm overture --out D:\leadgen\data\exports\vadodara_osm
```

### Extra Output Formats (`--format`)

Available formats alongside the default `_crm.csv` and `.xlsx`:
- `json` — JSON array
- `jsonl` — JSON Lines
- `vcard` — `.vcf` contacts file
- `per-tier` — separate `_A.csv`, `_B.csv`, `_C.csv` files
- `report` — `.leads.md` summary report

```powershell
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --out D:\leadgen\data\exports\vadodara_full --format json vcard report
```

### Full Help

```powershell
D:\leadgen\.venv\Scripts\leadgen.exe --help
```
