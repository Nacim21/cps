#!/usr/bin/env python3
"""Local reset service for the isolated CPS testbed."""

import json
import subprocess
import sys
import threading
from datetime import datetime, timezone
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


TEST_STATE = {
    "status": "idle",
    "message": "Ready to run test.",
    "result_file": None,
}


def run_test():
    result_file = None

    try:
        script = ROOT.parents[1] / "fuzzer/stage-p/mbmeas.py"

        output_dir = ROOT / "captures/experiments/hmi-tests"
        output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S%fZ"
        )

        output = output_dir / f"timing_{timestamp}.jsonl"

        command = [
            "docker", "run", "--rm", "-i",
            "--network", "modbus-dam-lab_modbus-lab",
            "--entrypoint", "python",
            "modbus-dam-lab-inlet",
            "-", "timing", "172.28.10.20", "5020", "1", "10",
        ]

        with script.open("r") as source:
            result = subprocess.run(
                command,
                stdin=source,
                capture_output=True,
                text=True,
                cwd=ROOT,
                check=True,
            )

        records = [
            json.loads(line)
            for line in result.stdout.splitlines()
            if line.strip()
        ]

        samples = [
            r for r in records
            if r.get("tag") == "timing_sample"
        ]

        normal = sum(
            r.get("rt") == "normal" for r in samples
        )

        output.write_text(result.stdout, encoding="utf-8")
        result_file = str(output.relative_to(ROOT))

        if len(samples) != 10:
            raise RuntimeError("Incomplete measurement results.")

        status = "success"
        message = (
            f"Test completed. {normal}/10 normal responses."
        )

        print(f"Results saved: {output}", flush=True)

    except Exception as exc:
        print(f"Test failed: {exc}", flush=True)
        status = "error"
        message = "Test failed. Check host terminal."

    with LOCK:
        TEST_STATE.update(
            status=status,
            message=message,
            result_file=result_file,
        )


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
            "X-Lab-Reset, X-Lab-Test"
        )
        self.end_headers()

    def do_GET(self):
        if not self.allowed_request():
            return self.send_json({"error": "Forbidden"}, 403)

        with LOCK:
            if self.path == "/api/reset/status":
                state = dict(STATE)
            elif self.path == "/api/test/status":
                state = dict(TEST_STATE)
            elif self.path == "/api/operations/status":
                state = {
                    "reset": dict(STATE),
                    "test": dict(TEST_STATE),
                }
            else:
                return self.send_json(
                    {"error": "Not found"}, 404
                )

        self.send_json(state)

    def do_POST(self):
        if not self.allowed_request():
            return self.send_json({"error": "Forbidden"}, 403)

        if self.path == "/api/reset":
            header = "X-Lab-Reset"
            state = STATE
            worker = run_reset
            message = "Restoring the lab environment..."

        elif self.path == "/api/test":
            header = "X-Lab-Test"
            state = TEST_STATE
            worker = run_test
            message = "Running read-only Modbus test..."

        else:
            return self.send_json(
                {"error": "Not found"}, 404
            )

        if self.headers.get(header) != "1":
            return self.send_json({"error": "Forbidden"}, 403)

        with LOCK:
            if (
                STATE["status"] == "running"
                or TEST_STATE["status"] == "running"
            ):
                return self.send_json(
                    {"error": "Another operation is running"},
                    409,
                )

            state.update(status="running", message=message)

            if state is TEST_STATE:
                state["result_file"] = None

        threading.Thread(target=worker).start()

        self.send_json(
            {"status": "running", "message": message},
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
