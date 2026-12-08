#!/usr/bin/env python3
"""Bounded, read-only Modbus inventory. Does not know which devices exist."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import ipaddress
import socket
import threading
import time

from common import read_register, save_json


class RateLimiter:
    def __init__(self, per_second):
        self.interval = 1.0 / per_second
        self.lock = threading.Lock()
        self.next_time = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_time)
            self.next_time = slot + self.interval
        if slot > now:
            time.sleep(slot - now)


def probe_endpoint(ip, port, unit=1, timeout=0.7, limiter=None):
    """Return network evidence for a candidate, without consulting any reference."""
    responses, errors = [], []
    attempts = 0
    # A valid exception is useful evidence; it does not imply the read succeeded.
    for function in (3, 4):
        if limiter is not None:
            limiter.wait()
        attempts += 1
        try:
            result = read_register(ip, port, unit, function, 0, timeout, transaction=function)
            responses.append(result)
        except (OSError, ValueError) as exc:
            errors.append({"function": function, "error": str(exc)[:180]})
            if function == 3 and isinstance(exc, (ConnectionRefusedError, socket.timeout)):
                # One additional attempt on a later run is preferable to many retries.
                break
    return {"ip": str(ip), "port": port, "unit": unit, "confirmed": bool(responses),
            "responses": responses, "errors": errors, "requests_attempted": attempts}


def parse_scope(subnet, ports):
    network = ipaddress.ip_network(subnet, strict=True)
    if network.version != 4 or not network.is_private or network.num_addresses > 256:
        raise ValueError("Use the private IPv4 lab subnet, /24 or smaller")
    values = sorted(set(int(item) for item in ports.split(",")))
    if not values or len(values) > 8 or any(not 1 <= p <= 65535 for p in values):
        raise ValueError("Supply one to eight valid TCP ports")
    return network, values


def discover(subnet, ports, unit=1, timeout=0.7, workers=8, rate=20):
    network, ports = parse_scope(subnet, ports)
    limiter = RateLimiter(rate)
    started = time.monotonic()
    tasks = [(str(ip), port) for ip in network.hosts() for port in ports]
    def probe(pair):
        return probe_endpoint(pair[0], pair[1], unit, timeout, limiter)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(probe, tasks))
    found = []
    for item in records:
        if item["confirmed"]:
            found.append({"ip": item["ip"], "port": item["port"], "unit": unit,
                          "evidence": ["Validated response to my own read request"],
                          "responses": item["responses"]})
    ips = sorted({item["ip"] for item in found}, key=ipaddress.ip_address)
    return {"schema_version": 1, "mode": "active_queries", "created_utc": datetime.now(timezone.utc).isoformat(),
            "priors": {"subnet": str(network), "candidate_ports": ports, "unit": unit,
                       "protocol": "Modbus TCP", "addresses_tested": [0], "functions_tested": [3, 4]},
            "endpoints": found, "edges": [],
            "roles": [{"ip": ip, "role": "unknown", "physical_role": "unknown", "confidence": "unknown",
                       "evidence": ["Own read replies do not establish the operational role"]} for ip in ips],
            "quality": {"elapsed_seconds": round(time.monotonic() - started, 3),
                        "candidates_tried": len(tasks), "requests_attempted": sum(r["requests_attempted"] for r in records),
                        "confirmed_endpoints": len(found)},
            "probe_results": records,
            "limitations": ["Only the declared candidate ports and unit were tested; not an all-port scan.",
                            "A timeout does not prove the device is absent.",
                            "No operational communication graph is observable from these own-request replies alone.",
                            "No PLC role, physical meaning, control rule, or vulnerability is claimed."]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--subnet", required=True)
    p.add_argument("--ports", default="5020,15020")
    p.add_argument("--unit", type=int, default=1)
    p.add_argument("--timeout", type=float, default=0.7)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--rate", type=float, default=20)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    if not 0 <= a.unit <= 255 or not .1 <= a.timeout <= 3 or not 1 <= a.workers <= 16 or not 1 <= a.rate <= 30:
        p.error("Use unit 0..255, timeout .1..3, workers 1..16, and rate 1..30")
    try:
        result = discover(a.subnet, a.ports, a.unit, a.timeout, a.workers, a.rate)
    except ValueError as exc:
        p.error(str(exc))
    save_json(a.out, result)
    print("Confirmed {} Modbus endpoints; {} requests attempted in {:.1f}s.".format(
        len(result["endpoints"]), result["quality"]["requests_attempted"], result["quality"]["elapsed_seconds"]), flush=True)
    for endpoint in result["endpoints"]:
        print("  {}:{}  role=unknown".format(endpoint["ip"], endpoint["port"]))


if __name__ == "__main__":
    main()
