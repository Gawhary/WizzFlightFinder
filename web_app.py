"""Small single-user web interface for launching findByPrice.py searches."""

from __future__ import annotations

import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "findByPrice.py"
HOST = os.environ.get("WIZZ_WEB_HOST", "127.0.0.1")
PORT = int(os.environ.get("WIZZ_WEB_PORT", os.environ.get("PORT", "8080")))
ACCESS_TOKEN = os.environ.get("WIZZ_WEB_TOKEN", "")
MAX_PRIORITY_AIRPORTS = 20
MAX_DATE_SPAN = 450
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
JOB_PROCESSES: dict[str, subprocess.Popen] = {}
ACTIVE_JOB: str | None = None


def authorized(handler: BaseHTTPRequestHandler) -> bool:
    if not ACCESS_TOKEN:
        return True
    supplied = handler.headers.get("Authorization", "")
    expected = f"Bearer {ACCESS_TOKEN}"
    return hmac.compare_digest(supplied, expected)


def send_json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def terminate_process(process: subprocess.Popen) -> None:
    try:
        if process.poll() is None:
            process.terminate()
    except OSError:
        # The child may have exited after poll() but before terminate().
        pass


def scan_worker(job_id: str, options: dict) -> None:
    global ACTIVE_JOB
    with tempfile.TemporaryDirectory(prefix="wizz-fares-") as temp_dir:
        output_path = Path(temp_dir) / "results.json"
        command = [
            sys.executable,
            "-u",
            str(SCRIPT),
        ]
        if options["priority_airports"]:
            command.extend(["--priority-airports", options["priority_airports"]])
        command.extend([
            "--target-eur",
            str(options["target_eur"]),
            "--max-under-eur",
            str(options["max_under_eur"]),
            "--max-over-eur",
            str(options["max_over_eur"]),
            "--days-ahead",
            str(options["days_from"]),
            str(options["days_to"]),
            "--stop-on-exact-match"
            if options["stop_on_exact_match"]
            else "--continue-after-exact",
            "--json-output",
            str(output_path),
        ])
        try:
            with JOBS_LOCK:
                if JOBS[job_id]["cancel_requested"]:
                    JOBS[job_id]["status"] = "cancelled"
                    if ACTIVE_JOB == job_id:
                        ACTIVE_JOB = None
                    return

            with subprocess.Popen(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            ) as process:
                with JOBS_LOCK:
                    JOB_PROCESSES[job_id] = process
                    if JOBS[job_id]["cancel_requested"]:
                        JOBS[job_id]["status"] = "cancelling"
                        terminate_process(process)
                    else:
                        JOBS[job_id]["status"] = "running"
                assert process.stdout is not None
                for line in process.stdout:
                    with JOBS_LOCK:
                        JOBS[job_id]["logs"].append(line.rstrip())
                return_code = process.wait()

            with JOBS_LOCK:
                cancelled = JOBS[job_id]["cancel_requested"]
            result = (
                json.loads(output_path.read_text(encoding="utf-8"))
                if not cancelled and output_path.exists()
                else None
            )
            with JOBS_LOCK:
                JOBS[job_id]["result"] = result
                if cancelled:
                    JOBS[job_id]["status"] = "cancelled"
                    JOBS[job_id]["error"] = "Search stopped by user."
                else:
                    JOBS[job_id]["status"] = "succeeded" if return_code == 0 and result else "failed"
                    if return_code != 0:
                        JOBS[job_id]["error"] = f"Scanner exited with code {return_code}. Check the log."
                    elif result is None:
                        JOBS[job_id]["error"] = "Scanner finished without producing a results file."
        except Exception as error:
            with JOBS_LOCK:
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = str(error)
                JOBS[job_id]["logs"].append(f"Web server error: {error}")
        finally:
            with JOBS_LOCK:
                JOB_PROCESSES.pop(job_id, None)
                if ACTIVE_JOB == job_id:
                    ACTIVE_JOB = None


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "WizzFareScout/1.0"

    def log_message(self, format: str, *args: object) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/config":
            send_json(self, 200, {"auth_required": bool(ACCESS_TOKEN)})
            return
        if path.startswith("/api/") and not authorized(self):
            send_json(self, 401, {"error": "Access key required or invalid."})
            return
        if path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is None:
                    send_json(self, 404, {"error": "Search not found."})
                    return
                send_json(self, 200, dict(job))
            return
        if path not in {"/", "/index.html"}:
            self.send_error(404)
            return
        page = (ROOT / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(page)

    def do_POST(self) -> None:
        global ACTIVE_JOB
        path = urlparse(self.path).path
        cancel_match = re.fullmatch(r"/api/jobs/([a-f0-9]+)/cancel", path)
        if path != "/api/search" and cancel_match is None:
            send_json(self, 404, {"error": "Not found."})
            return
        if not authorized(self):
            send_json(self, 401, {"error": "Access key required or invalid."})
            return
        origin = self.headers.get("Origin", "")
        if not origin or urlparse(origin).netloc != self.headers.get("Host", ""):
            send_json(self, 403, {"error": "Search requests must come from this website."})
            return
        if self.headers.get_content_type() != "application/json":
            send_json(self, 415, {"error": "Expected an application/json request."})
            return
        if cancel_match:
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
                if content_length > 1_024:
                    raise ValueError("Request body is too large.")
                if content_length:
                    json.loads(self.rfile.read(content_length))
            except (ValueError, json.JSONDecodeError) as error:
                send_json(self, 400, {"error": str(error)})
                return
            job_id = cancel_match.group(1)
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is None:
                    send_json(self, 404, {"error": "Search not found."})
                    return
                if job["status"] in {"succeeded", "failed", "cancelled"}:
                    send_json(self, 409, {"error": "This search has already finished."})
                    return
                process = JOB_PROCESSES.get(job_id)
                if process is not None and process.poll() is not None:
                    send_json(self, 409, {"error": "This search is already finishing."})
                    return
                job["cancel_requested"] = True
                job["status"] = "cancelling"
            if process is not None:
                terminate_process(process)
            send_json(self, 202, {"status": "cancelling"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length < 1 or content_length > 16_384:
                raise ValueError("Request body is empty or too large.")
            options = json.loads(self.rfile.read(content_length))
            normalized = validate_options(options)
        except (ValueError, TypeError, json.JSONDecodeError) as error:
            send_json(self, 400, {"error": str(error)})
            return

        with JOBS_LOCK:
            if ACTIVE_JOB is not None:
                send_json(self, 409, {"error": "A search is already running. Wait for it to finish."})
                return
            job_id = uuid.uuid4().hex
            JOBS[job_id] = {
                "status": "queued",
                "options": normalized,
                "logs": [],
                "result": None,
                "error": None,
                "cancel_requested": False,
            }
            ACTIVE_JOB = job_id
        threading.Thread(target=scan_worker, args=(job_id, normalized), daemon=True).start()
        send_json(self, 202, {"job_id": job_id})


def validate_options(options: object) -> dict:
    if not isinstance(options, dict):
        raise ValueError("Expected a JSON object of search settings.")
    raw_airports = options.get("priority_airports", "")
    if not isinstance(raw_airports, str):
        raise ValueError("Priority airports must be comma-separated IATA codes.")
    airport_tokens = [
        token.strip().upper() for token in raw_airports.split(",") if token.strip()
    ]
    if len(airport_tokens) > MAX_PRIORITY_AIRPORTS:
        raise ValueError(
            f"Limit each search to {MAX_PRIORITY_AIRPORTS} priority airports."
        )
    if any(re.fullmatch(r"[A-Z]{3}", airport) is None for airport in airport_tokens):
        raise ValueError(
            "Each priority airport must be a three-letter IATA code, such as EIN."
        )

    def number(key: str, label: str, minimum: float, maximum: float) -> float:
        try:
            value = float(options.get(key))
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label} must be a number.") from error
        if not minimum <= value <= maximum:
            raise ValueError(f"{label} must be between {minimum:g} and {maximum:g}.")
        return value

    def days(key: str, label: str) -> int:
        raw = options.get(key)
        if isinstance(raw, bool):
            raise ValueError(f"{label} must be a whole number.")
        try:
            value = int(raw)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label} must be a whole number.") from error
        if not 0 <= value <= MAX_DATE_SPAN:
            raise ValueError(f"{label} must be between 0 and {MAX_DATE_SPAN} days.")
        return value

    target = number("target_eur", "Target fare", 0.01, 100_000)
    under = number("max_under_eur", "Below-target tolerance", 0, 100_000)
    over = number("max_over_eur", "Above-target tolerance", 0, 100_000)
    days_from = days("days_from", "Start day")
    days_to = days("days_to", "End day")
    if days_to < days_from:
        raise ValueError("End day must be greater than or equal to start day.")
    stop_on_exact_match = options.get("stop_on_exact_match", False)
    if not isinstance(stop_on_exact_match, bool):
        raise ValueError("Stop-on-exact-match must be true or false.")
    priority_airports = ",".join(dict.fromkeys(airport_tokens))
    return {
        "priority_airports": priority_airports,
        "target_eur": target,
        "max_under_eur": under,
        "max_over_eur": over,
        "days_from": days_from,
        "days_to": days_to,
        "stop_on_exact_match": stop_on_exact_match,
    }


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), RequestHandler)
    print(f"Fare Scout is listening on http://{HOST}:{PORT}")
    if ACCESS_TOKEN:
        print("Access-key authentication is enabled.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Fare Scout.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
