# Wizz Fare Scout

A personal mobile-friendly webpage for entering search settings, running the Python fare scanner, and viewing live results. The page itself is static, but the search must run on a Python server: a standalone static host cannot execute the script or securely call the airline API from the browser.

## Run it on your computer

Install Python 3.10+ and the scanner dependencies:

```powershell
python -m pip install flywizz airportsdata
```

Start the web app from this folder:

```powershell
python web_app.py
```

Open `http://127.0.0.1:8080`. Every search covers the full direct Wizz network. Enter airport IATA codes such as `EIN, WAW` to prioritize routes whose origin and destination are both in that list, followed by routes touching one priority airport, and then all other routes. Leave the field blank to use `PRIORITY_AIRPORTS` configured in the script. Set the fare and date options, then choose **Run fare search**. Use **Stop search** to terminate the active scan. Progress and matches appear in the page. The server allows one search at a time and limits the priority list to 20 airports and the date range to 450 days ahead.

To use it from your phone while it is connected to the same network, set `WIZZ_WEB_HOST=0.0.0.0`, start the server, and open `http://<computer-LAN-address>:8080` on the phone. Set `WIZZ_WEB_TOKEN` if you want to require an access key; leave it unset to allow anyone who can reach the server to run searches. On PowerShell:

```powershell
$env:WIZZ_WEB_HOST = "0.0.0.0"
# Optional: omit this line to allow access without an app token.
$env:WIZZ_WEB_TOKEN = "choose-a-long-random-secret"
python web_app.py
```

When configured, the page asks for the access key. It is kept in that browser tab's session storage and sent only to this server.

## Host it remotely

Deploy this project to any always-on Python host that can make outbound HTTPS requests. Install dependencies from `requirements.txt` and run `python web_app.py`. Set `WIZZ_WEB_HOST=0.0.0.0` if the platform requires binding to its assigned interface, and `PORT` (or `WIZZ_WEB_PORT`) to its required port. `WIZZ_WEB_TOKEN` is optional: if unset, anyone who can reach the app can start searches. Use the host's HTTPS reverse proxy/TLS. The built-in server is intended for personal use and is not a hardened internet-facing production server; unauthenticated public access can consume the host's resources and trigger many upstream timetable requests.

This is a small, single-process app: active searches and progress logs live in memory and are lost if the server restarts. The server runs the scanner in a child process and keeps `findByPrice.py` independently runnable from a terminal.

## Run the scanner directly

With no arguments, `findByPrice.py` uses its configured full-network scan and priority routes:

```powershell
python findByPrice.py
```

For a targeted terminal scan and optional JSON output:

```powershell
python findByPrice.py --priority-airports EIN,WAW --target-eur 65.99 --max-under-eur 1 --max-over-eur 5 --days-ahead 90 450 --json-output results.json
```

Fares and availability can change before booking. This is an unofficial project and is not affiliated with Wizz Air.
