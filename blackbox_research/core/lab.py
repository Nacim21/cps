#!/usr/bin/env python3
"""Host-side examiner: run a blind discovery tool against the five-PLC Docker lab.

This file can read the answer key. It is never copied or mounted into the tool.
It never sends Modbus writes or changes the target lab state.
"""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from examiner.truth import PROFILE, build_truth, score, render_report

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LAB = ROOT.parent / "testbed" / "dam-lab"
DEFAULT_IMAGE = "cps-blackbox-tool:1"
LABEL = "org.cps-blackbox.run"


class LabError(RuntimeError):
    pass


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def command(args, cwd=None, timeout=45, live=False):
    """No shell interpolation; all paths/arguments remain separate argv entries."""
    try:
        result = subprocess.run([str(arg) for arg in args], cwd=cwd, text=True,
                                stdout=None if live else subprocess.PIPE,
                                stderr=None if live else subprocess.PIPE, timeout=timeout)
    except FileNotFoundError as exc:
        raise LabError("Command unavailable: " + str(args[0])) from exc
    except subprocess.TimeoutExpired as exc:
        raise LabError("Command timed out: " + " ".join(map(str, args[:3]))) from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "See command output above.").strip()
        raise LabError("{} failed:\n{}".format(" ".join(map(str, args[:3])), detail[-4000:]))
    if list(map(str, args[:2])) == ["docker", "logs"]:
        return (result.stdout or "") + (result.stderr or "")
    return result.stdout or ""


def compose(lab, args, **kwargs):
    return command(["docker", "compose", "--project-directory", str(lab)] + list(args), cwd=lab, **kwargs)


def inspect_lab(lab):
    """Examiner-only setup checks. None of these records go into discovery inputs."""
    lab = Path(lab).expanduser().resolve()
    if not (lab / "compose.yaml").is_file():
        raise LabError("No compose.yaml in {}. Use --lab with your testbed/dam-lab folder.".format(lab))
    if not shutil.which("docker"):
        raise LabError("Docker command not found. Install/open Docker Desktop first.")
    command(["docker", "info", "--format", "{{.ServerVersion}}"])
    config = json.loads(compose(lab, ["config", "--format", "json"]))
    truth = build_truth(lab, config)
    project = config.get("name")
    if not project:
        raise LabError("Compose did not provide a project name")
    ids = compose(lab, ["ps", "--all", "--quiet"]).split()
    if not ids:
        raise LabError("Lab containers are not running. Start the lab from this checkout first.")
    inspected = json.loads(command(["docker", "inspect"] + ids))
    services = {}
    for container in inspected:
        labels = container.get("Config", {}).get("Labels") or {}
        name = labels.get("com.docker.compose.service")
        if name not in config["services"]:
            continue
        if name in services:
            raise LabError("Multiple containers for service {}; this profile expects one.".format(name))
        if not container.get("State", {}).get("Running"):
            raise LabError("Service {} is not running. Check docker compose ps/logs.".format(name))
        old_dir = labels.get("com.docker.compose.project.working_dir")
        if old_dir and Path(old_dir).expanduser().resolve() != lab:
            raise LabError("{} was created from a different checkout: {}\n"
                           "This is the same Compose project, not an isolated lab. From {}, run:\n"
                           "docker compose up -d --build --force-recreate\n"
                           "That restarts/reset the local simulation using this checkout.".format(name, old_dir, lab))
        services[name] = container
    missing = set(config["services"]) - set(services)
    if missing:
        raise LabError("Missing running services: " + ", ".join(sorted(missing)))
    network_config = config.get("networks", {}).get("modbus-lab", {})
    network_name = network_config.get("name") or project + "_modbus-lab"
    net = json.loads(command(["docker", "network", "inspect", network_name]))[0]
    if net.get("Driver") != "bridge" or not net.get("Internal"):
        raise LabError("Expected the isolated internal Docker bridge; check the lab Compose file.")
    subnets = [entry["Subnet"] for entry in net.get("IPAM", {}).get("Config", []) if ":" not in entry.get("Subnet", "")]
    if len(subnets) != 1:
        raise LabError("Expected exactly one IPv4 lab subnet")
    subnet = ipaddress.ip_network(subnets[0], strict=True)
    if not subnet.is_private or subnet.num_addresses > 256:
        raise LabError("This starter supports one private /24-or-smaller IPv4 lab subnet")
    for endpoint in truth["endpoints"]:
        container = services[endpoint["service"]]
        actual = container.get("NetworkSettings", {}).get("Networks", {}).get(network_name, {}).get("IPAddress")
        if actual != endpoint["ip"]:
            raise LabError("Runtime/config address mismatch for " + endpoint["service"])
        if ipaddress.ip_address(actual) not in subnet:
            raise LabError("Endpoint outside declared lab subnet")
    declared_ports = sorted({endpoint["port"] for endpoint in truth["endpoints"]})
    # These are declared prior knowledge, not a discovered endpoint list.
    ports = ",".join(str(port) for port in declared_ports)
    metadata = {"lab_dir": str(lab), "project": project, "network": network_name, "subnet": str(subnet),
                "candidate_ports": declared_ports, "unit_prior": 1,
                "containers": {name: {"id": c["Id"], "image_id": c.get("Image"),
                                      "started_at": c.get("State", {}).get("StartedAt")}
                               for name, c in services.items()}}
    try:
        metadata["git_commit"] = command(["git", "rev-parse", "HEAD"], cwd=lab).strip()
        metadata["git_status"] = command(["git", "status", "--porcelain"], cwd=lab).splitlines()
    except LabError:
        metadata["git_commit"] = "not available"
    return {"lab": lab, "config": config, "truth": truth, "services": services,
            "network": network_name, "subnet": str(subnet), "ports": ports, "metadata": metadata}


def bind_mount(path, target, readonly=False):
    path = Path(path).resolve()
    if "," in str(path):
        raise LabError("Please place the starter in a path without commas")
    value = "type=bind,source={},target={}".format(path, target)
    return value + (",readonly" if readonly else "")


def base_run(name, run_id, image, network="none", mounts=()):
    args = ["docker", "run", "--name", name, "--label", LABEL + "=" + run_id,
            "--network", network, "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--read-only", "--pids-limit", "64", "--memory", "256m", "--cpus", "1",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m"]
    args += ["--rm"]
    for value in mounts:
        args += ["--mount", value]
    return args + [image]


def cleanup(run_id):
    """Remove only this starter's temporary containers, never any lab service."""
    try:
        ids = command(["docker", "ps", "--all", "--quiet", "--filter", "label=" + LABEL + "=" + run_id]).split()
        if ids:
            command(["docker", "rm", "--force"] + ids)
    except LabError as exc:
        print("Cleanup note:", exc, file=sys.stderr)




def latest_run():
    marker = ROOT / "results" / "LATEST.txt"
    if not marker.is_file():
        raise LabError("Run experiment 01 first: results/LATEST.txt is missing")
    path = Path(marker.read_text().strip()).resolve()
    if not path.is_relative_to((ROOT / "results").resolve()):
        # Uploaded ZIP archives may retain absolute paths from their old location.
        relocated = (ROOT / "results" / path.name).resolve()
        if not relocated.is_dir():
            raise LabError("LATEST.txt points outside this project's results folder")
        path = relocated
    return path


STAGE_FOLDERS = {
    1: ("01_endpoint_discovery", "active"),
    2: ("02_protocol_fingerprint", "fingerprint"),
    3: ("03_device_classification", "identification"),
    4: ("04_register_interfaces", "functional"),
    5: ("05_functional_relationships", "repeated"),
}


def previous_file(root, stage, filename):
    """Read new stage folders, or old stage folders from already completed experiments."""
    for folder in STAGE_FOLDERS[stage]:
        candidate = Path(root) / folder / filename
        if candidate.is_file():
            return candidate
    raise LabError("Missing experiment {} input {}. Run the earlier experiment first.".format(stage, filename))


def stage_folder(root, stage):
    folder = Path(root) / STAGE_FOLDERS[stage][0]
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def require_image(image):
    try:
        command(["docker", "image", "inspect", image])
    except LabError as exc:
        raise LabError("Build the observer first: python3 manage.py build") from exc


def build_image(image=DEFAULT_IMAGE):
    command(["docker", "build", "--tag", image, str(ROOT / "tool")], timeout=900, live=True)


def new_run(setup):
    run_id = "modbus-research_" + datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%SZ") + "_" + uuid.uuid4().hex[:6]
    root = ROOT / "results" / run_id
    (root / "private").mkdir(parents=True, exist_ok=False)
    save_json(root / "private" / "ground_truth.json", setup["truth"])
    save_json(root / "private" / "runtime.json", setup["metadata"])
    save_json(root / "manifest.json", {
        "run_id": run_id,
        "requested_mode": "external_only_modbus_reads",
        "prior_knowledge": {"subnet": setup["subnet"], "candidate_ports": setup["ports"],
                            "unit": 1, "protocol": "Modbus TCP"},
        "capture_access": "None",
        "physical_names_supplied_to_tool": False,
        "source_supplied_to_tool": False,
        "truth_frozen_before_discovery": True,
    })
    return run_id, root


def run_endpoint_discovery(lab=DEFAULT_LAB, image=DEFAULT_IMAGE):
    """Run only read-only scanning; private truth stays on host for postscan scoring."""
    import hashlib
    import html
    setup = inspect_lab(lab)
    require_image(image)
    run_id, root = new_run(setup)
    output = stage_folder(root, 1)
    args = base_run('cpsbb-' + run_id + '-scan', run_id, image, setup['network'],
                    [bind_mount(output, '/out')])
    args += ['scan.py', '--subnet', setup['subnet'], '--ports', setup['ports'],
             '--unit', '1', '--out', '/out/predictions.json']
    print('Scanning approved subnet using Modbus read-only requests...', flush=True)
    try:
        command(args, timeout=240, live=True)
        inventory_path = output / 'predictions.json'
        bytes_ = inventory_path.read_bytes()
        evaluation = score(setup['truth'], json.loads(bytes_))
        evaluation['predictions_sha256'] = hashlib.sha256(bytes_).hexdigest()
        save_json(output / 'evaluation.json', evaluation)
        (output / 'report.md').write_text(render_report(evaluation))
        summary = ("Endpoints found: {}/{}; direct PLC/device links: not observable from own replies."
                   .format(evaluation['endpoints']['correct'], evaluation['endpoints']['expected']))
        (root / 'report.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<title>01 Endpoint Discovery</title><h1>01 - Endpoint discovery</h1><p>'
            + html.escape(summary) + '</p><p>This is external-only read discovery. Examiner truth was not given to the tool.</p></html>')
        (ROOT / 'results' / 'LATEST.txt').write_text(str(root.resolve()) + '\n')
        print('Independent scan:', inventory_path, flush=True)
        print('Report:', root / 'report.html', flush=True)
        return root
    finally:
        cleanup(run_id)
