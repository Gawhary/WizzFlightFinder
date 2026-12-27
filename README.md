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

Open `http://127.0.0.1:8080`. Every search covers the full direct Wizz network. Enter airport IATA codes such as `EIN, WAW` to prioritize routes whose origin and destination are both in that list, followed by routes touching one priority airport, and then all other routes. Leave the field blank to use `PRIORITY_AIRPORTS` configured in the script. Set the fare and date options, then choose **Run fare search**. Progress and matches appear in the page. The server allows one search at a time and limits the priority list to 20 airports and the date range to 450 days ahead.

To use it from your phone while it is connected to the same network, set `WIZZ_WEB_HOST=0.0.0.0`, set a private access key, start the server, and open `http://<computer-LAN-address>:8080` on the phone. On PowerShell:

```powershell
$env:WIZZ_WEB_HOST = "0.0.0.0"
$env:WIZZ_WEB_TOKEN = "choose-a-long-random-secret"
python web_app.py
```

The page will ask for the access key. It is kept in that browser tab's session storage and sent only to this server. Do not use a guessable key.

## Host it remotely

Deploy this project to any always-on Python host that can make outbound HTTPS requests. Install `flywizz` and `airportsdata`, set `WIZZ_WEB_TOKEN` to a long random secret, and run `python web_app.py`. Set `WIZZ_WEB_HOST=0.0.0.0` if the platform requires binding to its assigned interface, and `WIZZ_WEB_PORT` to its required port (the default is `8080`). Put the app behind the host's HTTPS reverse proxy/TLS; the built-in server is intended for personal use and is not a hardened internet-facing production server. Do not expose it publicly without the access key and HTTPS.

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
