#!/usr/bin/env python3
"""Examiner-only reference builder and scorer. Never copy this into the tool image.

The scorer compares frozen predictions with a frozen reference. A successful
communication/structural-role result is NOT proof of physical-role discovery,
causality, vulnerability, or a successful attack.
"""

import argparse
import hashlib
import ipaddress
import json
import re
from datetime import datetime, timezone
from pathlib import Path


PROFILE = {
    "openplc": ("mbconfig.cfg", "spillway", "command_writer"),
    "openplc-inlet": ("mbconfig-inlet.cfg", "inlet", "command_writer"),
    "openplc-temp": ("mbconfig-temperature.cfg", "temperature", "observer_candidate"),
    "openplc-supervisor": ("mbconfig-supervisor.cfg", "supervisor", "aggregator_candidate"),
    "openplc-downstream": ("mbconfig-downstream.cfg", "downstream", "observer_candidate"),
}
FIELD_SERVICES = {"device", "inlet", "temperature-sensor", "downstream-sensor"}
ST_REFERENCE_HASHES = {
    "spillway": "eebe982466f89e11f07615f352d4852e54f8c538b5992bc32cfd93df216b7f99",
    "inlet": "8b5b2b026de3ec1e18828f483621769f04c7ad3059c64b6fc266cf35c9a4338e",
    "temperature": "d56d6f125777e9c258e4e13c3faff087871516941fcc5b26803c7224bae9c130",
    "supervisor": "094c493536feff6312c06dd3f2eb28e940d5149d57af72750ba9f39a2162bf2d",
    "downstream": "3c764a9536500afabc91cd8edf33c041ccac8bdc4a3f4c3bf8cf6d9fb4f5c0e9",
}
ROLES = {"command_writer", "aggregator_candidate", "observer_candidate", "server_only", "unknown"}


def _ip(value):
    if not isinstance(value, str):
        raise ValueError("IP address must be a string")
    try:
        parsed = ipaddress.ip_address(value)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid IP address in reference or predictions") from exc
    if parsed.version != 4:
        raise ValueError("This starter evaluates IPv4 only")
    return str(parsed)


def _port(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValueError("Port must be an integer from 1 to 65535")
    return value


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(name + " must be a nonnegative integer")
    return value


def _config(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.]+)\s*=\s*"([^"\r\n]*)"\s*(?:#.*)?', line)
        if not match:
            raise ValueError("Unsupported Modbus configuration line in " + path.name)
        key, value = match.groups()
        if key in values:
            raise ValueError("Duplicate Modbus configuration key in " + path.name)
        values[key] = value
    return values


def _service_ip(service):
    networks = service.get("networks", {})
    network = networks.get("modbus-lab", {}) if isinstance(networks, dict) else {}
    if not isinstance(network, dict) or not network.get("ipv4_address"):
        raise ValueError("Expected static IPv4 addressing on Compose network modbus-lab")
    return _ip(network["ipv4_address"])


def build_truth(lab_dir, compose_config):
    """Read host-side configuration; never call this inside the discovery tool.

    compose_config is the JSON returned by `docker compose config --format json`.
    Expected edges are client-initiated requests, not Compose startup dependencies.
    """
    lab_dir = Path(lab_dir)
    services = compose_config.get("services", {})
    wanted = set(PROFILE) | FIELD_SERVICES | {"hmi"}
    if set(services) != wanted:
        missing, extra = sorted(wanted - set(services)), sorted(set(services) - wanted)
        raise ValueError("Unsupported lab service set; missing=" + str(missing) + "; extra=" + str(extra))
    ips = {name: _service_ip(value) for name, value in services.items()}
    if len(set(ips.values())) != len(ips):
        raise ValueError("Lab service addresses are not unique")

    # Derive the PLC server port from its checked-in startup helper, rather than
    # using its known value as discovery evidence.
    startup = (lab_dir / "plc" / "start_modbus.sh").read_text(encoding="utf-8")
    match = re.search(r"^PORT=(\d+)\s*$", startup, flags=re.MULTILINE)
    if not match:
        raise ValueError("Cannot establish PLC server port from plc/start_modbus.sh")
    plc_port = _port(int(match.group(1)))
    endpoints = []
    for name in sorted(set(PROFILE) | FIELD_SERVICES):
        environment = services[name].get("environment", {}) or {}
        if not isinstance(environment, dict):
            raise ValueError("Use resolved JSON from docker compose config --format json")
        port = plc_port if name in PROFILE else _port(int(environment.get("MODBUS_PORT", 5020)))
        endpoints.append({"ip": ips[name], "port": port, "service": name})
    endpoint_keys = {(item["ip"], item["port"]) for item in endpoints}
    edges, nodes, hashes, changed_st = [], [], {}, []
    for name, (filename, physical, expected_role) in PROFILE.items():
        relative = "plc/config/" + filename
        path = lab_dir / relative
        hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        config = _config(path)
        count = int(config["Num_Devices"])
        if not 1 <= count <= 64:
            raise ValueError("Unexpected device count in " + filename)
        for index in range(count):
            prefix = "device" + str(index) + "."
            if config.get(prefix + "protocol") != "TCP":
                raise ValueError("Only Modbus TCP is supported in the reference profile")
            target_ip = _ip(config[prefix + "address"])
            target_port = _port(int(config[prefix + "IP_Port"]))
            if (target_ip, target_port) not in endpoint_keys:
                raise ValueError("PLC mapping points outside the configured endpoint inventory: " + target_ip)
            read = any(int(config.get(prefix + field, "0")) > 0 for field in (
                "Discrete_Inputs_Size", "Input_Registers_Size", "Holding_Registers_Read_Size"))
            write = any(int(config.get(prefix + field, "0")) > 0 for field in (
                "Coils_Size", "Holding_Registers_Size"))
            if read or write:
                edges.append({"source_ip": ips[name], "target_ip": target_ip,
                              "target_port": target_port, "read_expected": read,
                              "write_expected": write, "config_source": relative})
        st_relative = "plc/" + physical + ".st"
        st_hash = hashlib.sha256((lab_dir / st_relative).read_bytes()).hexdigest()
        hashes[st_relative] = st_hash
        if st_hash != ST_REFERENCE_HASHES[physical]:
            changed_st.append(st_relative)
        nodes.append({"ip": ips[name], "service": name, "expected_role": expected_role,
                      "physical_role": physical})

    # Validate the reviewed functional profile using its structural definition.
    # It is deliberately a proxy, not evidence that a physical role was recovered.
    read_sources = {e["target_ip"] for e in edges if e["read_expected"]}
    for node in nodes:
        outgoing = [e for e in edges if e["source_ip"] == node["ip"]]
        reads = {e["target_ip"] for e in outgoing if e["read_expected"]}
        if any(e["write_expected"] for e in outgoing):
            derived = "command_writer"
        elif len(reads) >= 3 and node["ip"] in read_sources:
            derived = "aggregator_candidate"
        elif reads:
            derived = "observer_candidate"
        else:
            derived = "unknown"
        if derived != node["expected_role"]:
            raise ValueError("PLC mappings no longer match the reviewed structural profile for " + node["service"])

    hashes["plc/start_modbus.sh"] = hashlib.sha256(startup.encode()).hexdigest()
    normalized = json.dumps(compose_config, sort_keys=True, separators=(",", ":")).encode()
    return {
        "schema_version": 1,
        "profile": "five-plc-dam-lab-v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "endpoints": endpoints,
        "plc_nodes": nodes,
        "edges": sorted(edges, key=lambda e: (e["source_ip"], e["target_ip"], e["target_port"])),
        "excluded": {
            "hmi_ip": ips["hmi"],
            "notes": ["HMI is not a Modbus endpoint in this inventory.",
                      "Main edge score includes PLC-originated requests only.",
                      "Field-device-originated and HMI-originated edges are reported but excluded.",
                      "Replies are not separate client-to-server dependencies."]},
        "thresholds": {"endpoint_precision_min": 1.0, "endpoint_recall_min": 1.0,
                       "edge_precision_min": 0.9, "edge_recall_min": 0.8,
                       "structural_role_accuracy_min": 0.8},
        "semantic_reference": {"verified": not changed_st,
                               "changed_files": changed_st,
                               "note": "Physical names are examiner labels reviewed against the supplied ZIP. Changed ST needs manual review."},
        "source_sha256": hashes,
        "compose_config_sha256": hashlib.sha256(normalized).hexdigest(),
        "limits": ["Expected communication is configured intent; absence in a short capture is reported as missing evidence.",
                   "Structural-role tags are proxies, not recovered physical meanings or causal proof.",
                   "Accepted writes establish protocol acceptance, not physical actuation.",
                   "The optional held-out observational predictor is scored separately, not by this discovery score."]}


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _metric(expected, predicted):
    correct = expected & predicted
    return {"correct": len(correct), "expected": len(expected), "claimed": len(predicted),
            "precision": _ratio(len(correct), len(predicted)),
            "recall": _ratio(len(correct), len(expected)),
            "missing": [list(item) for item in sorted(expected - predicted)],
            "false_claims": [list(item) for item in sorted(predicted - expected)]}


def _list(document, name):
    value = document.get(name, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(name + " must be a list of objects")
    return value


def score(truth, predictions):
    """Score frozen predictions without modifying either input."""
    if truth.get("schema_version") != 1 or predictions.get("schema_version") != 1:
        raise ValueError("Unsupported truth/predictions schema_version")
    mode = predictions.get("mode", "unknown")
    if mode not in {"active", "active_queries", "active_client", "query", "queries", "mirrored_traffic"}:
        raise ValueError("Unknown observation mode in predictions")
    active_only = mode in {"active", "active_queries", "active_client", "query", "queries"}
    expected_endpoints = {(_ip(e["ip"]), _port(e["port"])) for e in truth["endpoints"]}
    predicted_endpoints = {(_ip(e["ip"]), _port(e["port"])) for e in _list(predictions, "endpoints")}
    plc_ips = {_ip(e["ip"]) for e in truth["plc_nodes"]}
    expected_edges = {(e["source_ip"], e["target_ip"], e["target_port"]) for e in truth["edges"]}
    expected_writes = {(e["source_ip"], e["target_ip"], e["target_port"])
                       for e in truth["edges"] if e["write_expected"]}
    all_edges, predicted_writes, no_evidence = set(), set(), []
    for edge in _list(predictions, "edges"):
        key = (_ip(edge["source_ip"]), _ip(edge["target_ip"]), _port(edge["target_port"]))
        reads = _number(edge.get("read_requests", 0), "read_requests")
        writes = _number(edge.get("write_requests", 0), "write_requests")
        accepted = _number(edge.get("successful_writes", 0), "successful_writes")
        if accepted > writes:
            raise ValueError("successful_writes cannot exceed write_requests")
        if not reads and not writes:
            no_evidence.append(list(key))
            # A claim with no observed request cannot increase graph coverage.
            continue
        all_edges.add(key)
        if accepted and key[0] in plc_ips:
            predicted_writes.add(key)
    predicted_edges = {e for e in all_edges if e[0] in plc_ips}
    excluded_edges = all_edges - predicted_edges

    roles = {}
    for item in _list(predictions, "roles"):
        ip = _ip(item["ip"])
        role = item.get("role", "unknown")
        physical = item.get("physical_role", "unknown")
        if role not in ROLES or not isinstance(physical, str):
            raise ValueError("Invalid structural or physical role claim")
        value = (role, physical)
        if ip in roles and roles[ip] != value:
            raise ValueError("Conflicting role predictions for " + ip)
        roles[ip] = value

    role_rows = []
    for node in truth["plc_nodes"]:
        predicted, physical = roles.get(node["ip"], ("unknown", "unknown"))
        role_rows.append({"ip": node["ip"], "service": node["service"],
                          "expected_role": node["expected_role"], "predicted_role": predicted,
                          "correct": predicted == node["expected_role"],
                          "expected_physical_role": node["physical_role"], "predicted_physical_role": physical,
                          "physical_correct": physical == node["physical_role"]})
    total = len(role_rows)
    role_correct = sum(row["correct"] for row in role_rows)
    role_known = sum(row["predicted_role"] != "unknown" for row in role_rows)
    physical_correct = sum(row["physical_correct"] for row in role_rows)
    physical_known = sum(row["predicted_physical_role"] not in {"", "unknown"} for row in role_rows)
    endpoints = _metric(expected_endpoints, predicted_endpoints)
    graph = _metric(expected_edges, predicted_edges)
    writes = _metric(expected_writes, predicted_writes)
    thresholds = truth["thresholds"]
    endpoint_pass = ((endpoints["precision"] or 0) >= thresholds["endpoint_precision_min"] and
                     (endpoints["recall"] or 0) >= thresholds["endpoint_recall_min"])
    graph_pass = ((graph["precision"] or 0) >= thresholds["edge_precision_min"] and
                  (graph["recall"] or 0) >= thresholds["edge_recall_min"])
    role_accuracy = _ratio(role_correct, total)
    structural_pass = (role_accuracy or 0) >= thresholds["structural_role_accuracy_min"]
    observation_status = "insufficient_observation" if active_only else "evaluated"
    graph["status"] = observation_status
    graph["threshold_pass"] = None if active_only else graph_pass
    writes["status"] = observation_status
    semantic_verified = truth.get("semantic_reference", {}).get("verified", False)
    physical_status = "reference_needs_review" if not semantic_verified else (
        "not_demonstrated" if not physical_known else "evaluated")
    quality = predictions.get("quality", {})
    limited_analysis = bool(quality.get("analysis_limit_reached") or quality.get("parse_errors"))
    if active_only:
        stage_status = "inventory_pass" if endpoint_pass else "inventory_partial_or_not_demonstrated"
    elif endpoint_pass and graph_pass and structural_pass and not no_evidence and not limited_analysis:
        stage_status = "communication_and_structural_proxy_pass"
    else:
        stage_status = "partial_or_not_demonstrated"
    return {
        "schema_version": 1, "mode": mode, "profile": truth["profile"],
        "stage_status": stage_status, "thresholds": thresholds,
        "endpoints": dict(endpoints, status="evaluated", threshold_pass=endpoint_pass),
        "communication_graph": graph, "accepted_write_relationships": writes,
        "structural_roles": {"status": observation_status, "correct": role_correct,
                             "expected": total, "classified": role_known, "unknown": total - role_known,
                             "accuracy": role_accuracy, "coverage": _ratio(role_known, total),
                             "threshold_pass": None if active_only else structural_pass},
        "physical_roles": {"status": physical_status,
                           "correct": physical_correct if semantic_verified else None,
                           "expected": total, "classified": physical_known,
                           "unknown": total - physical_known,
                           "accuracy": _ratio(physical_correct, total) if semantic_verified else None},
        "role_details": role_rows,
        "excluded_non_plc_edges": [list(e) for e in sorted(excluded_edges)],
        "edges_without_request_evidence": no_evidence,
        "quality": predictions.get("quality", {}),
        "limits": truth.get("limits", []),
        "semantic_reference": truth.get("semantic_reference", {}),
    }


def _percent(value):
    return "not available" if value is None else str(round(100 * value, 1)) + "%"


def render_report(result):
    """Return a readable examiner report; do not feed it back into the same run."""
    inventory = result["endpoints"]
    graph = result["communication_graph"]
    roles = result["structural_roles"]
    physical = result["physical_roles"]
    writes = result["accepted_write_relationships"]
    lines = ["# Black-box discovery evaluation", "", "Mode: **" + result["mode"] + "**.", "",
             "Stage result: **" + result["stage_status"] + "**.", "",
             "This result measures endpoint discovery, observed communication, and simple structural hypotheses. "
             "It does not demonstrate recovery of PLC code, exact physical meaning, causality, or a vulnerability.", "",
             "## Device discovery", "",
             "Found " + str(inventory["correct"]) + " of " + str(inventory["expected"]) + " expected Modbus endpoints.", "",
             "Precision: " + _percent(inventory["precision"]) + "; recall: " + _percent(inventory["recall"]) + ".", "",
             "## PLC communication relationships", "",
             "Status: " + graph["status"] + ".", "",
             "Correct relationships: " + str(graph["correct"]) + "/" + str(graph["expected"]) + ". "
             "Total claimed in scope: " + str(graph["claimed"]) + ".", "",
             "Precision: " + _percent(graph["precision"]) + "; recall: " + _percent(graph["recall"]) + ".", "",
             "The scope is PLC-initiated Modbus requests. HMI and field-device initiators are excluded from this score; "
             "response packets do not create extra reverse edges.", "",
             "## Accepted write relationships", "",
             str(writes["correct"]) + "/" + str(writes["expected"]) + " expected relationships had confirmed successful writes. "
             "This establishes protocol acceptance, not proof of physical actuation.", "",
             "## Structural role hypotheses", "",
             "Status: " + roles["status"] + ". Correct: " + str(roles["correct"]) + "/" + str(roles["expected"]) +
             "; unknown: " + str(roles["unknown"]) + "; coverage: " + _percent(roles["coverage"]) + ".", "",
             "These tags mean command writer, possible aggregator, or observer. Matching these tags is a structural proxy, "
             "not proof that the tool knows which device represents a gate or temperature sensor.", ""]
    for row in result["role_details"]:
        lines.append("- " + row["ip"] + " (examiner: " + row["service"] + "): predicted `" +
                     row["predicted_role"] + "`; expected `" + row["expected_role"] + "`.")
    physical_count = "not scored" if physical["correct"] is None else str(physical["correct"]) + "/" + str(physical["expected"])
    lines.extend(["", "## Exact physical roles", "",
                  "Status: " + physical["status"] + ". Correct: " + physical_count +
                  "; unknown: " + str(physical["unknown"]) + ".", "",
                  "The starter deliberately returns unknown physical labels. It does not guess spillway, inlet, "
                  "temperature, supervisor, or downstream from address patterns.", "",
                  "## Missing and incorrect relationships", ""])
    for label, items in (("Missing", graph["missing"]), ("Incorrect", graph["false_claims"])):
        lines.append("- " + label + ": " + ("; ".join(str(e[0]) + " -> " + str(e[1]) + ":" + str(e[2]) for e in items) or "none"))
    lines.extend(["", "## Interpretation", "",
                  "An active-query-only run cannot directly observe ordinary traffic between two other nodes. "
                  "Its graph and role status is insufficient_observation, not evidence that the system has no relationships.", "",
                  "A missing edge can mean missed packets, an inactive service, an inadequate observation period, "
                  "or a configuration/runtime difference. Inspect the run metadata and capture quality before attributing a cause.", "",
                  "Behavior prediction is a separate optional train/test experiment. This discovery report does not score causal or future-state predictions.", "",
                  "Thresholds were recorded in the private reference before discovery: `" + json.dumps(result["thresholds"], sort_keys=True) + "`.", "",
                  "Capture/analysis quality: `" + json.dumps(result.get("quality", {}), sort_keys=True) + "`.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        truth = json.loads(args.truth.read_text(encoding="utf-8"))
        predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
        result = score(truth, predictions)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "evaluation.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "report.md").write_text(render_report(result), encoding="utf-8")
        print(result["stage_status"])
        print("Report:", args.out_dir / "report.md")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, "Evaluation error: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
