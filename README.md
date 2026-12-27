# Wizz Fare Scout

A small mobile-friendly GitHub Pages dashboard for the fare finder. The existing Python scanner remains available for terminal use; it can also export its results as JSON for the static page.

## Publish the website

1. Push this repository to GitHub.
2. Open **Settings → Pages** in the repository.
3. Under **Build and deployment**, choose **Deploy from a branch**, select the default branch and **/(root)**, then save.
4. Open **Actions → Refresh fare snapshot → Run workflow** once to create the first results snapshot. The workflow commits it to `data/latest.json`.
5. Visit the Pages URL shown in Settings → Pages. The dashboard is responsive and works on mobile.

The workflow refreshes the snapshot every 12 hours. Use **Run a search** on the page to open the workflow's manual-run screen. Set route pairs (such as `EIN-WAW,EIN-WRO`), target price, tolerance, and days-ahead range, then start the workflow. The GitHub Actions run commits updated results; refresh the webpage when it completes.

For scheduled refreshes to commit `data/latest.json`, ensure **Settings → Actions → General → Workflow permissions** permits read and write access. Branch protection rules must also allow the workflow's commit.

## Run the scanner in a terminal

Install the Python dependencies:

```powershell
python -m pip install flywizz airportsdata
```

Run with the defaults configured in `findByPrice.py`:

```powershell
python findByPrice.py
```

Optional arguments support targeted runs and JSON export:

```powershell
python findByPrice.py --routes EIN-WAW,EIN-WRO --target-eur 65.99 --max-under-eur 1 --max-over-eur 5 --days-ahead 90 450 --json-output data/latest.json
```

Omit `--routes` to retain the script's normal full-network scan (priority routes are checked first). A full-network scan can make many requests and take a long time; the Pages workflow intentionally scans only the route pairs you select.

## Why the website shows snapshots

GitHub Pages serves static files and cannot safely act as a live proxy to Wizz Air's timetable service. The API session/token handshake and browser cross-origin restrictions prevent a reliable direct call from a page hosted on `github.io`. Instead, GitHub Actions runs the same Python scanner and publishes a small JSON snapshot. This requires no API key in the webpage and keeps the Python script usable locally.

Fare data is indicative and can change before booking. This is an unofficial project and is not affiliated with Wizz Air.
