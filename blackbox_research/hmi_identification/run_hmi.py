#!/usr/bin/env python3
"""Run read-only HMI discovery using VALID saved Modbus-only results.

Examiner-side launcher. Checks target identity using Docker, refreshes only missing
prerequisites, and never supplies Docker truth, source, or HMI address to observer.
"""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parent
BASE = HERE.parent.parent
DEFAULT_ROOT = BASE / 'blackbox_research'
DEFAULT_LAB = BASE / 'testbed' / 'dam-lab'
IMAGE = 'cps-blackbox-tool:1'

# Only components that supply the five-PLC testbed are required. The attacker
# service is an optional test actor; a stopped attacker must not block read-only
# HMI discovery or invalidate a saved baseline.
REQUIRED_SERVICES = frozenset({
    'device', 'inlet', 'temperature-sensor', 'downstream-sensor', 'hmi',
    'openplc', 'openplc-inlet', 'openplc-temp',
    'openplc-supervisor', 'openplc-downstream',
})

STAGES = {
    1: ('01_endpoint_discovery', 'active', 'predictions.json'),
    2: ('02_protocol_fingerprint', 'fingerprint', 'fingerprints.json'),
    3: ('03_device_classification', 'identification', 'identification.json'),
    4: ('04_register_interfaces', 'functional', 'functions.json'),
}


class TrialError(Exception):
    pass


def run_cmd(args, cwd=None, timeout=90, show=False):
    try:
        result = subprocess.run([str(s) for s in args], cwd=cwd, text=True,
                                stdout=None if show else subprocess.PIPE,
                                stderr=None if show else subprocess.PIPE,
                                timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise TrialError(str(exc)) from exc
    if result.returncode:
        raise TrialError('{} failed: {}'.format(' '.join(map(str, args[:4])),
                       (result.stderr or result.stdout or 'see output').strip()[-1600:]))
    return (result.stdout or '').strip()


def load_json(path):
    try:
        data = json.loads(Path(path).read_text())
        if not isinstance(data, dict):
            raise ValueError('expected JSON object')
        return data
    except (OSError, ValueError) as exc:
        raise TrialError('Invalid or missing JSON {}: {}'.format(path, exc)) from exc


def stage_file(run_dir, stage):
    modern, legacy, filename = STAGES[stage]
    for dirname in (modern, legacy):
        p = run_dir / dirname / filename
        if p.is_file():
            return p
    return None


def stage5_file(run_dir):
    candidates = list(run_dir.glob('05_functional_relationships/*/repeat_relationships.json'))
    candidates += list(run_dir.glob('repeated/*/repeat_relationships.json'))
    candidates += list(run_dir.glob('05_functional_relationships/repeat_relationships.json'))
    candidates += list(run_dir.glob('repeated/repeat_relationships.json'))
    for p in sorted(candidates, reverse=True):
        try:
            if isinstance(load_json(p).get('rounds'), (list, int)):
                return p
        except TrialError:
            continue
    return None


def find_latest(root):
    marker = root / 'results' / 'LATEST.txt'
    if not marker.is_file():
        return None
    content = marker.read_text().strip()
    if not content:
        return None
    p = Path(content).expanduser()
    # Preserve compatibility with ZIPs that hold an old user's absolute path.
    safe_root = (root / 'results').resolve()
    if not p.is_absolute():
        p = (root / p).resolve()
    else:
        p = p.resolve()
    if not p.is_relative_to(safe_root):
        p = safe_root / p.name
    return p if p.is_dir() else None


def docker_state(lab):
    """Examiner-only current runtime signature; never sent to the observer."""
    config = json.loads(run_cmd(['docker', 'compose', 'config', '--format', 'json'], cwd=lab))
    project = config.get('name')
    if not project:
        raise TrialError('Docker compose has no project name')
    ids = run_cmd(['docker', 'compose', 'ps', '--all', '-q'], cwd=lab).split()
    if not ids:
        raise TrialError('No running lab containers. Start the dam lab first.')
    raw = json.loads(run_cmd(['docker', 'inspect'] + ids, timeout=90))
    services = {}
    for c in raw:
        labels = c.get('Config', {}).get('Labels') or {}
        if labels.get('com.docker.compose.project') != project:
            continue
        name = labels.get('com.docker.compose.service')
        if not name or name not in REQUIRED_SERVICES:
            # Includes the optional 'attacker' service. It is deliberately
            # ignored even when stopped, and never enters the cache signature.
            continue
        if not c.get('State', {}).get('Running'):
            raise TrialError('Required lab service not running: ' + name)
        if name in services:
            raise TrialError('More than one container for required service: ' + name)
        services[name] = c
    missing = REQUIRED_SERVICES - services.keys()
    if missing:
        raise TrialError('Required dam services missing: ' + ', '.join(sorted(missing)))
    netinfo = services['device'].get('NetworkSettings', {}).get('Networks', {})
    modbus = [n for n in netinfo if n.endswith('modbus-lab')]
    hmi_nets = services['hmi'].get('NetworkSettings', {}).get('Networks', {})
    hmi = [n for n in hmi_nets if n.endswith('hmi-access')]
    if len(modbus) != 1 or len(hmi) != 1:
        raise TrialError('Expected one modbus-lab and one hmi-access Docker network')
    m_net, h_net = modbus[0], hmi[0]
    if m_net == h_net:
        raise TrialError('Modbus and HMI networks are identical')
    net = json.loads(run_cmd(['docker', 'network', 'inspect', m_net]))[0]
    scopes = [i['Subnet'] for i in net.get('IPAM', {}).get('Config', [])
              if ':' not in i.get('Subnet', '')]
    if len(scopes) != 1:
        raise TrialError('Expected one Modbus IPv4 subnet')
    subnet = str(ipaddress.ip_network(scopes[0], strict=True))
    if not ipaddress.ip_network(subnet).is_private:
        raise TrialError('Refusing nonprivate network')
    try:
        commit = run_cmd(['git', 'rev-parse', 'HEAD'], cwd=lab)
    except TrialError:
        commit = None
    return {
        'project': project, 'network': m_net, 'hmi_network': h_net,
        'subnet': subnet, 'lab_dir': str(lab.resolve()), 'git_commit': commit,
        'containers': {name: {
            'id': c['Id'], 'image_id': c.get('Image'),
            'started_at': c.get('State', {}).get('StartedAt')
        } for name, c in services.items()}
    }


def verify_saved_target(saved, current):
    """Reject any incomplete or changed runtime; safe conservative cache reuse."""
    problems = []
    for key in ('lab_dir', 'project', 'network', 'subnet'):
        if saved.get(key) != current.get(key):
            problems.append(key + ' differs from saved run')
    if not saved.get('git_commit') or saved['git_commit'] != current.get('git_commit'):
        problems.append('lab Git commit differs/is unavailable')
    old = saved.get('containers')
    now = current.get('containers')
    # Original study manifests can include an optional 'attacker' container.
    # Compare only required components so stopping/restarting the attacker
    # does not invalidate otherwise identical read-only observations.
    if not isinstance(old, dict) or not isinstance(now, dict):
        problems.append('saved/current container signature missing')
    else:
        missing_old = REQUIRED_SERVICES - old.keys()
        missing_now = REQUIRED_SERVICES - now.keys()
        if missing_old or missing_now:
            problems.append('required container/service set changed: missing saved={} current={}'.format(
                ','.join(sorted(missing_old)) or '-',
                ','.join(sorted(missing_now)) or '-'))
        for service in sorted(REQUIRED_SERVICES & old.keys() & now.keys()):
            for key in ('id', 'image_id', 'started_at'):
                if not old[service].get(key) or old[service][key] != now[service][key]:
                    problems.append('{} {} changed'.format(service, key))
    return problems


def inspect_one_run(latest, current):
    if not latest:
        return None, ['No saved experiment run found'], []
    try:
        runtime = load_json(latest / 'private' / 'runtime.json')
        manifest = load_json(latest / 'manifest.json')
    except TrialError as exc:
        return None, [str(exc)], []
    problems = verify_saved_target(runtime, current)
    if not manifest.get('truth_frozen_before_discovery') or not manifest.get('run_id'):
        problems.append('saved baseline manifest incomplete')
    if manifest.get('physical_names_supplied_to_tool') is not False:
        problems.append('saved baseline did not confirm physical names were excluded')
    if manifest.get('source_supplied_to_tool') is not False:
        problems.append('saved baseline did not confirm source was excluded')
    if manifest.get('capture_access') not in (None, 'None'):
        problems.append('saved baseline had network-capture visibility')
    if problems:
        return None, problems, []
    completed = []
    for stage in range(1, 5):
        f = stage_file(latest, stage)
        if f:
            try:
                obj = load_json(f)
                if stage == 1 and (obj.get('mode') != 'active_queries'
                                   or not isinstance(obj.get('endpoints'), list)
                                   or not obj['endpoints']):
                    continue
                if stage in (3, 4) and (not isinstance(obj.get('endpoints'), list)
                                        or not obj['endpoints']):
                    continue
                completed.append(stage)
            except TrialError:
                pass
    if stage5_file(latest):
        completed.append(5)
    return latest, [], completed


def saved_hmi_baseline(root):
    marker = HERE / 'results' / 'BASELINE_LAST.txt'
    if not marker.is_file():
        return None
    try:
        p = Path(marker.read_text().strip()).expanduser().resolve()
        if p.is_relative_to((root / 'results').resolve()) and p.is_dir():
            return p
    except (OSError, ValueError):
        pass
    return None


def inspect_cache(root, current, require_all=False):
    # Prefer original LATEST, but accept a validated HMI-specific refreshed
    # baseline so a stale original LATEST marker need not be overwritten.
    candidates = [find_latest(root), saved_hmi_baseline(root)]
    errors = []
    valid = []
    for candidate in candidates:
        if candidate and all(candidate != p for p, _ in valid):
            r, why, stages = inspect_one_run(candidate, current)
            if r:
                valid.append((r, stages))
            else:
                errors.extend(why)
    if valid:
        desired = (1, 2, 3, 4, 5) if require_all else (1, 3, 4)
        valid.sort(key=lambda x: (sum(n in x[1] for n in desired), x[0].name), reverse=True)
        root_run, stages = valid[0]
        return root_run, [], stages
    return None, errors or ['No saved experiment run found'], []


def ensure_baseline(root, lab, current, all_five=False, force=False, seconds=600, check_only=False):
    latest, reasons, completed = inspect_cache(root, current, require_all=all_five)
    if force:
        latest, reasons, completed = None, ['Fresh baseline explicitly requested'], []
    needed = (1, 2, 3, 4, 5) if all_five else (1, 3, 4)
    if latest and all(n in completed for n in needed):
        print('REUSE: Saved Modbus run matches current lab; stages available:', completed, flush=True)
        print('Saved run:', latest, flush=True)
        return latest, False
    if reasons:
        print('Saved baseline NOT reusable:', '; '.join(reasons), flush=True)
    else:
        print('Saved run is current, but prerequisites are missing:',
              [n for n in needed if n not in completed], flush=True)
    if check_only:
        return latest, True
    if not root.is_dir():
        raise TrialError('Existing research project not found: ' + str(root))
    marker = root / 'results' / 'LATEST.txt'
    previous_marker = marker.read_text() if marker.is_file() else None
    made_new = latest is None or 1 not in completed
    try:
        if made_new:
            print('Running Experiment 01 (new valid baseline). Old results retained.', flush=True)
            run_cmd([sys.executable, root / 'experiments' / '01_endpoint_discovery.py', '--lab', lab],
                    cwd=root, timeout=400, show=True)
            latest = find_latest(root)
            if not latest or not stage_file(latest, 1):
                raise TrialError('Experiment 01 did not produce a valid inventory')
            completed = [1]
        else:
            # Original stage scripts always read this pointer; a validated HMI
            # cache may be distinct from the original study's LATEST pointer.
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(str(latest) + '\n')
        for stage in needed:
            if stage in completed or stage == 1:
                continue
            if stage == 5:
                print('Running Experiment 05 (long observation; manual examiner changes are separate).', flush=True)
                argv = [sys.executable, root / 'experiments' / '05_functional_relationships.py',
                        '--lab', lab, '--seconds', str(seconds)]
                timeout = seconds + 300
            else:
                script = root / 'experiments' / {
                    2: '02_protocol_fingerprint.py', 3: '03_device_classification.py',
                    4: '04_register_interfaces.py'
                }[stage]
                argv = [sys.executable, script, '--lab', lab]
                timeout = 700
                print('Running missing Experiment {:02d} only.'.format(stage), flush=True)
            run_cmd(argv, cwd=root, timeout=timeout, show=True)
            completed.append(stage)
        # Validate again in case the lab containers were recreated mid-scan.
        final_current = docker_state(lab)
        final, errs, stages = inspect_one_run(latest, final_current)
        if errs or not final or not all(n in stages for n in needed):
            raise TrialError('Baseline changed or incomplete after scans: ' + '; '.join(errs)
                             + ' stages=' + str(stages))
        (HERE / 'results').mkdir(parents=True, exist_ok=True)
        (HERE / 'results' / 'BASELINE_LAST.txt').write_text(str(final) + '\n')
        return final, True
    finally:
        if not all_five and previous_marker is not None:
            # Even on a failed experiment, preserve the old verified-report
            # entry point. Refreshed HMI-only baseline has a separate marker.
            marker.write_text(previous_marker)
            if made_new:
                print('Original research LATEST.txt restored; HMI baseline tracked separately.', flush=True)

def inventory_from_results(root, current):
    """Create minimal tool-output-only input; never include examiner truth."""
    a = load_json(stage_file(root, 1))
    b = load_json(stage_file(root, 3))
    endpoints = []
    kinds = {}
    for obj in b.get('endpoints', []):
        if isinstance(obj, dict):
            kinds[(obj.get('ip'), obj.get('port'))] = (obj.get('classification') or {}).get('candidate_type', 'unknown')
    scope = ipaddress.ip_network(current['subnet'])
    seen = set()
    for ep in a.get('endpoints', []):
        if not isinstance(ep, dict):
            continue
        host, port = ep.get('ip'), ep.get('port')
        try:
            if ipaddress.ip_address(host) not in scope or not isinstance(port, int):
                continue
        except (ValueError, TypeError):
            continue
        pair = (host, port)
        if pair in seen:
            continue
        seen.add(pair)
        endpoints.append({'ip': host, 'port': port, 'candidate_type': kinds.get(pair, 'unknown')})
    if not endpoints or not any(ep['candidate_type'] == 'plc_candidate' for ep in endpoints):
        raise TrialError('Valid baseline has no independently discovered PLC candidates')
    return {
        'origin': 'original_read_only_modbus_results',
        'origin_run_id': root.name,
        'endpoints': endpoints,
        'notes': 'No HMI address, names, source code, or actual role-to-IP mappings supplied.'
    }


def run_observer(out, lab, current, image, rounds=3, interval=2.0):
    """Run isolated observer and persist its evidence directly onto the host.

    Docker's archive/copy API is not reliable for collecting files located in a
    container tmpfs. Bind only the dedicated output directory (not any examiner
    sources or truth) so the result survives container cleanup and copy races.
    """
    name = 'cps-hmi-observer-' + uuid.uuid4().hex[:10]
    image_available = run_cmd(['docker', 'image', 'inspect', image, '--format', '{{.Id}}'])
    if not image_available:
        raise TrialError('Observer image missing. Run: cd ../blackbox_research && python3 manage.py build')
    evidence_path = out / 'enhanced.json'
    if evidence_path.exists():
        raise TrialError('Refusing to overwrite existing observer evidence: ' + str(evidence_path))
    mounts = [
        ('observer_hmi.py', '/trial/observer_hmi.py'),
        ('observer_util.py', '/trial/observer_util.py'),
    ]
    cmd = ['docker', 'run', '-d', '--name', name, '--network', current['network'],
           '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
           '--read-only', '--pids-limit', '64', '--memory', '256m',
           '--tmpfs', '/tmp:rw,nosuid,size=24m', '--entrypoint', 'python']
    for local, dest in mounts:
        cmd += ['--mount', 'type=bind,source={},target={},readonly'.format(HERE / local, dest)]
    cmd += ['--mount', 'type=bind,source={},target=/trial/inventory.json,readonly'.format(
        out / 'observer_inventory.json')]
    # Only a dedicated evidence directory is writable. No examiner truth is
    # ever put there. Observer writes evidence directly; no 'docker cp' step.
    evidence_dir = out / 'observer_output'
    evidence_dir.mkdir(parents=True, exist_ok=False)
    cmd += ['--mount', 'type=bind,source={},target=/trial/output'.format(evidence_dir)]
    # The observer is launched via docker exec. Keep the PID 1 process alive
    # throughout the scan and clean up explicitly in the finally block.
    cmd += [image, '-c', 'import time; time.sleep(3600)']
    try:
        run_cmd(cmd, timeout=35)
        run_cmd(['docker', 'network', 'connect', current['hmi_network'], name], timeout=35)
        print('Observer attached to Modbus + HMI networks; no names/API paths supplied.', flush=True)
        # Long observations may exceed the previous fixed 780-second limit.
        # The periodic adaptive read policy reduces work, while this bound
        # prevents a slow, otherwise healthy run from being cut off too early.
        budget = max(900, int(rounds * (interval + 25) + 300))
        run_cmd(['docker', 'exec', name, 'python', '/trial/observer_hmi.py',
                 '--inventory', '/trial/inventory.json', '--output', '/trial/output/enhanced.json',
                 '--rounds', str(rounds), '--interval', str(interval)],
                timeout=budget, show=True)
        mounted_output = evidence_dir / 'enhanced.json'
        if not mounted_output.is_file():
            raise TrialError('Observer finished but did not save output in mounted evidence directory')
        evidence = load_json(mounted_output)
        if evidence.get('status') not in ('hmi_found', 'no_hmi_discovered'):
            raise TrialError('Observer saved unexpected or incomplete experiment evidence')
        # Copy locally on the Mac, not through a Docker tmpfs archive API.
        import shutil
        shutil.copyfile(mounted_output, evidence_path)
        print('Observer evidence safely saved:', evidence_path, flush=True)
    finally:
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--research', type=Path, default=DEFAULT_ROOT)
    p.add_argument('--lab', type=Path, default=DEFAULT_LAB)
    p.add_argument('--image', default=IMAGE)
    p.add_argument('--check-only', action='store_true', help='Check saved baseline; do not run tests')
    p.add_argument('--fresh', action='store_true', help='Force a new baseline run instead of reuse')
    p.add_argument('--all-five', action='store_true', help='Require/run all original stages 01-05; stage 05 is long')
    p.add_argument('--relationship-seconds', type=int, default=600)
    p.add_argument('--rounds', type=int, default=3, help='HMI observation rounds (3..60)')
    p.add_argument('--interval', type=float, default=2.0, help='Pause between rounds in seconds')
    args = p.parse_args()
    lab = args.lab.expanduser().resolve()
    root = args.research.expanduser().resolve()
    if not 180 <= args.relationship_seconds <= 600:
        p.error('--relationship-seconds must be between 180 and 600')
    if not 3 <= args.rounds <= 60 or not 0.5 <= args.interval <= 10:
        p.error('--rounds must be 3..60, --interval must be 0.5..10')
    if not lab.is_dir():
        p.error('Dam lab directory missing: ' + str(lab))
    try:
        current = docker_state(lab)
        baseline, triggered = ensure_baseline(
            root, lab, current, all_five=args.all_five,
            force=args.fresh, seconds=args.relationship_seconds,
            check_only=args.check_only)
        if args.check_only:
            print('CHECK:', 'baseline needs refresh' if triggered else 'baseline can be reused')
            return 0
        current = docker_state(lab)
        out = HERE / 'results' / ('hmi-identification_' + datetime.now(timezone.utc).strftime('%Y-%m-%d_%H-%M-%SZ') + '_' + uuid.uuid4().hex[:5])
        out.mkdir(parents=True, exist_ok=False)
        payload = inventory_from_results(baseline, current)
        (out / 'observer_inventory.json').write_text(json.dumps(payload, indent=2) + '\n')
        (out / 'baseline_summary.json').write_text(json.dumps({
            'saved_run': baseline.name,
            'total_discovered': len(payload['endpoints']),
            'plc_candidates': sum(x['candidate_type'] == 'plc_candidate' for x in payload['endpoints']),
            'field_candidates': sum(x['candidate_type'] == 'field_endpoint_candidate' for x in payload['endpoints']),
            'reused_existing_baseline': not triggered,
        }, indent=2) + '\n')
        print('Running HMI test using {} original independently discovered endpoints.'.format(len(payload['endpoints'])), flush=True)
        active = HERE / 'results' / 'ACTIVE_HMI.txt'
        if active.exists():
            raise TrialError('Another HMI run may be active. Check Docker and remove stale ' + str(active) + ' only if no HMI observer is running.')
        active.write_text(str(out) + '\n')
        try:
            print('Read-only HMI observation only; no examiner interventions.', flush=True)
            run_observer(out, lab, current, args.image, rounds=args.rounds, interval=args.interval)
        except BaseException:
            (HERE / 'results' / 'FAILED_LAST.txt').write_text(str(out) + '\n')
            raise
        finally:
            if active.is_file() and active.read_text().strip() == str(out):
                active.unlink()
        # Strictly after observer container exits: examiner-only truth lookup.
        print('Observer finished. Examiner verification starts now.', flush=True)
        run_cmd([sys.executable, HERE / 'examiner_verify.py', out, lab], cwd=HERE, timeout=90, show=True)
        (HERE / 'results' / 'LATEST.txt').write_text(str(out) + '\n')
        report_path = out / 'hmi_feasibility_verified.html'
        friendly_path = out / 'HMI_PLC_Identification_Report.html'
        if not report_path.is_file():
            raise TrialError('Verified HMI report missing; no friendly link created')
        if not friendly_path.exists():
            friendly_path.symlink_to(report_path.name)
        print('HMI report:', friendly_path, flush=True)
        if sys.platform == 'darwin':
            subprocess.run(['open', str(friendly_path)], check=False)
        return 0
    except (TrialError, OSError, ValueError, KeyError, KeyboardInterrupt) as exc:
        print('STOPPED:', exc, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
