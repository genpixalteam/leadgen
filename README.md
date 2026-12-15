# Leadgen Workspace (`D:\leadgen`)

Standalone setup for `leadgen` (`1.4.1`), separated from `d:\sellLance`.

## One-Command Lead Generation

Run from `D:\leadgen` (or anywhere using the full path):

```powershell
# Default: Vadodara, Gujarat, India (web_design) -> data\exports\<market>_<vertical>_<timestamp>.xlsx
D:\leadgen\generate.ps1
```

With custom market, vertical, limit, or output name:

```powershell
D:\leadgen\generate.ps1 -Market "Surat, Gujarat, India" -Vertical web_design -Limit 50 -Name surat_web_design
```

With extra `leadgen` flags (such as `--strict`, `--no-enrich`, or `-Category`):

```powershell
D:\leadgen\generate.ps1 -Market "Vadodara, Gujarat, India" -Category restaurant clinic -Limit 30 --strict
```

## Direct CLI Usage

```powershell
D:\leadgen\.venv\Scripts\leadgen.exe --list
D:\leadgen\.venv\Scripts\leadgen.exe --vertical web_design --market "Vadodara, Gujarat, India" --out D:\leadgen\data\exports\vadodara_leads --format json
```
