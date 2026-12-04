#!/usr/bin/env python3
"""Local reset service for the isolated CPS testbed."""

import json
import subprocess
import sys
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_ORIGINS = {
    "http://localhost:8080",
    "http://127.0.0.1:8080",
}

ALLOWED_HOSTS = {
    "localhost:8081",
    "127.0.0.1:8081",
}

LOCK = threading.Lock()

STATE = {
    "status": "idle",
    "message": "Ready to reset environment."
}


def run_reset():
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-u",
                str(ROOT / "scripts/reset_experiment.py"),
                "--method",
                "manual",
            ],
            cwd=ROOT,
            check=False,
        )

        if result.returncode != 0:
            raise RuntimeError("Reset script failed.")

        status = "success"
        message = "Healthy five-PLC baseline restored."

    except Exception as exc:
        print(f"Reset failed: {exc}", flush=True)
        status = "error"
        message = "Reset failed. Check the reset server terminal."

    with LOCK:
        STATE.update(status=status, message=message)


class Handler(BaseHTTPRequestHandler):

    def allowed_request(self):
        return (
            self.headers.get("Origin") in ALLOWED_ORIGINS
            and self.headers.get("Host") in ALLOWED_HOSTS
        )

    def cors_headers(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header(
                "Access-Control-Allow-Origin", origin
            )
            self.send_header("Vary", "Origin")

    def send_json(self, data, status=200):
        body = json.dumps(data).encode("utf-8")

        self.send_response(status)
        self.cors_headers()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self.allowed_request():
            return self.send_json({"error": "Forbidden"}, 403)

        self.send_response(204)
        self.cors_headers()
        self.send_header(
            "Access-Control-Allow-Methods",
            "GET, POST, OPTIONS"
        )
        self.send_header(
            "Access-Control-Allow-Headers",
            "X-Lab-Reset"
        )
        self.end_headers()

    def do_GET(self):
        if not self.allowed_request():
            return self.send_json({"error": "Forbidden"}, 403)

        if self.path != "/api/reset/status":
            return self.send_json({"error": "Not found"}, 404)

        with LOCK:
            state = dict(STATE)

        self.send_json(state)

    def do_POST(self):
        if not self.allowed_request():
            return self.send_json({"error": "Forbidden"}, 403)

        if self.path != "/api/reset":
            return self.send_json({"error": "Not found"}, 404)

        if self.headers.get("X-Lab-Reset") != "1":
            return self.send_json({"error": "Forbidden"}, 403)

        with LOCK:
            if STATE["status"] == "running":
                return self.send_json(
                    {"error": "Reset already running"}, 409
                )

            STATE.update(
                status="running",
                message="Restoring the lab environment..."
            )

        threading.Thread(target=run_reset).start()

        self.send_json(
            {"status": "running", "message": "Reset started."},
            202,
        )


if __name__ == "__main__":
    server = ThreadingHTTPServer(
        ("127.0.0.1", 8081), Handler
    )

    print("HMI reset service running on 127.0.0.1:8081")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping reset service.")
    finally:
        server.server_close()
