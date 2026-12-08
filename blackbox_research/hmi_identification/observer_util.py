#!/usr/bin/env python3
"""Read-only network-observer trial. No known target IP, role, or HMI endpoint path.

Uses only directly attached IPv4 interfaces, ordinary HTTP GETs, and Modbus
function codes 03/04. Does not call Docker, read lab files, or use ground truth.
"""
import argparse
import concurrent.futures
import fcntl
import ipaddress
import json
import re
import socket
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

# Generic service guesses, not target IP addresses or PLC-role mappings.
WEB_PORTS = (80, 8080, 8000, 5000)
MODBUS_PORTS = (502, 5020, 15020)
TCP_TIMEOUT = 0.25


def interface_scopes():
    """Find connected subnets without Docker API, service names, or supplied IPs."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _, name in socket.if_nameindex():
            if name == "lo":
                continue
            try:
                def get_ioctl(request):
                    data = fcntl.ioctl(sock.fileno(), request,
                                       struct.pack('256s', name[:15].encode()))
                    return socket.inet_ntoa(data[20:24])
                addr = ipaddress.IPv4Address(get_ioctl(0x8915))  # SIOCGIFADDR
                mask = get_ioctl(0x891b)  # SIOCGIFNETMASK
                net = ipaddress.IPv4Network(f"{addr}/{mask}", strict=False)
                if not addr.is_private or addr.is_loopback or addr.is_link_local:
                    continue
                sampled = False
                if net.num_addresses > 512:
                    # Avoid sweeping a potentially huge network. Only sample
                    # this interface's local /24 and disclose this limit.
                    net = ipaddress.IPv4Network(f"{addr}/24", strict=False)
                    sampled = True
                found.append({"interface": name, "own_ip": str(addr),
                              "network": str(net), "sampled_24": sampled})
            except (OSError, ValueError, struct.error):
                continue
    return found


def scan_one(ip_port):
    host, port = ip_port
    try:
        with socket.create_connection((host, port), timeout=TCP_TIMEOUT):
            return (host, port)
    except OSError:
        return None


def discover_services(scopes):
    probes = set()
    for info in scopes:
        net = ipaddress.ip_network(info['network'])
        for ip in net.hosts():
            ip = str(ip)
            if ip == info['own_ip']:
                continue
            # Network gateways are not targets of this test.
            if ipaddress.ip_address(ip) == net.network_address + 1:
                continue
            for port in WEB_PORTS + MODBUS_PORTS:
                probes.add((ip, port))
    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=48) as pool:
        for result in pool.map(scan_one, sorted(probes)):
            if result:
                found.append(result)
    return found, len(probes)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def http_get(url, max_bytes=500_000):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'http' or not parsed.hostname:
        return None
    try:
        request = urllib.request.Request(url, headers={'User-Agent': 'readonly-hmi-trial/1.0'})
        with urllib.request.build_opener(NoRedirect).open(request, timeout=3) as response:
            if response.status != 200:
                return None
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                return None
            return body.decode('utf-8', errors='replace')
    except (OSError, ValueError, urllib.error.URLError):
        return None


def endpoint_paths_from_page(html_text):
    """Extract service routes from public HTML/JS; no hardcoded API path."""
    result = set()
    for path in re.findall(r'''["'`](/api/[a-zA-Z0-9_./-]+)["'`]''', html_text):
        result.add(path)
    for path in re.findall(r'''fetch\s*\(\s*["']([^"']+)["']''', html_text):
        if path.startswith('/') and not path.startswith('//'):
            result.add(path)
    return sorted(p for p in result if p.startswith('/') and len(p) <= 160)


def inspect_web_service(host, port):
    base = f'http://{host}:{port}'
    page = http_get(base + '/')
    if page is None:
        return None
    routes = set(endpoint_paths_from_page(page))
    # Retrieve only same-origin JS explicitly linked by the returned HTML.
    scripts = re.findall(r'''<script\b[^>]*src=["']([^"']+)["']''', page,
                         flags=re.IGNORECASE)
    for script in scripts[:8]:
        resolved = urllib.parse.urlsplit(urllib.parse.urljoin(base + '/', script))
        if resolved.hostname != host or resolved.port not in (None, port):
            continue
        body = http_get(urllib.parse.urlunsplit(resolved))
        if body:
            routes.update(endpoint_paths_from_page(body))
    for path in sorted(routes)[:20]:
        text = http_get(base + path)
        if not text:
            continue
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            continue
        # General structure recognition, not a hardcoded equipment-role name.
        if isinstance(data, dict) and isinstance(data.get('plcs'), dict):
            return {"address": base, "discovered_path": path,
                    "plc_roles": sorted(data['plcs']), "state": data}
    return {"address": base, "discovered_paths": sorted(routes), "plc_roles": []}


def receive_exact(sock, size):
    result = b''
    while len(result) < size:
        segment = sock.recv(size - len(result))
        if not segment:
            raise OSError('Socket closed')
        result += segment
    return result


def modbus_read(host, port, function, address, count):
    """FC03/04 exclusively. Returns (is_modbus_protocol, values_or_None)."""
    request = struct.pack('>HHHBBHH', 1, 0, 6, 1, function, address, count)
    try:
        with socket.create_connection((host, port), timeout=1.5) as sock:
            sock.settimeout(1.5)
            sock.sendall(request)
            header = receive_exact(sock, 7)
            transaction, protocol, length, unit = struct.unpack('>HHHB', header)
            if transaction != 1 or protocol != 0 or length < 2 or length > 253:
                return False, None
            frame = receive_exact(sock, length - 1)
            if len(frame) >= 2 and frame[0] == function | 0x80:
                return True, None  # valid Modbus exception: no readable values
            if len(frame) < 2 or frame[0] != function or frame[1] != count * 2:
                return False, None
            if len(frame) != 2 + count * 2:
                return False, None
            values = struct.unpack('>' + ('H' * count), frame[2:])
            return True, list(values)
    except (OSError, ValueError, struct.error):
        return False, None


def inspect_modbus(host, port):
    valid = False
    for fc in (4, 3):
        protocol, _ = modbus_read(host, port, fc, 0, 1)
        valid |= protocol
    if not valid:
        return None
    readings = {}
    broad = False
    # Generic first-120-register sweep, matching the original Modbus-only
    # experiment's breadth; no preselected special addresses around 100.
    for fc in (4, 3):
        for start in range(0, 120, 10):
            _, values = modbus_read(host, port, fc, start, 10)
            if values is not None:
                broad = True
                for offset, val in enumerate(values):
                    readings[f'FC{fc}:R{start + offset}'] = val
            else:
                # A failed block read can indicate a sparse valid interface.
                for address in range(start, start + 10):
                    _, single = modbus_read(host, port, fc, address, 1)
                    if single is not None:
                        readings[f'FC{fc}:R{address}'] = single[0]
    return {"endpoint": f'{host}:{port}', "broad_block_read": broad,
            "values": readings}


def numeric_features(role, state):
    plcs = state.get('plcs', {})
    source = plcs.get(role, {})
    features = []
    if isinstance(source, dict):
        internal = source.get('internal', {})
        if isinstance(internal, dict):
            for key, val in internal.items():
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    continue
                if any(word in key.lower() for word in
                       ('cycle', 'epoch', 'timestamp', 'heartbeat', 'count',
                        'stale', 'age_seconds')):
                    continue
                if val <= 1 or val > 65535:
                    continue
                if float(val).is_integer():
                    features.append({"field": 'internal.' + key,
                                     "raw": int(val), "scaled": False})
    # Additional public numeric measurements with the same role name.
    other = state.get(role)
    if isinstance(other, dict):
        for key, val in other.items():
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                continue
            if any(word in key.lower() for word in ('heartbeat', 'count', 'age')):
                continue
            if val <= 1:
                continue
            for factor in (1, 10, 100):
                raw = val * factor
                if raw <= 65535 and abs(round(raw) - raw) < 0.00001:
                    features.append({"field": key, "raw": int(round(raw)),
                                     "scaled": factor != 1, "factor": factor})
    return features


def build_rankings(hmi, controllers):
    """Value matching only: cautious ranking, abstains when evidence is weak."""
    if not hmi or not hmi.get('state') or not controllers:
        return []
    state = hmi['state']
    roles = sorted(state.get('plcs', {}))
    fs = {role: numeric_features(role, state) for role in roles}
    role_value_frequency = Counter()
    for items in fs.values():
        role_value_frequency.update({f['raw'] for f in items})
    device_value_frequency = Counter()
    for item in controllers:
        device_value_frequency.update(set(item['values'].values()))
    output = []
    for role in roles:
        ranks = []
        # Deduplicate equal numbers within each role (do not double-count).
        unique_features = {}
        for f in fs[role]:
            n = f['raw']
            if n not in unique_features or (unique_features[n]['scaled'] and not f['scaled']):
                unique_features[n] = f
        for device in controllers:
            found = set(device['values'].values())
            matches = []
            score = 0.0
            for value, feature in unique_features.items():
                if value not in found:
                    continue
                # Shared values (e.g., 25%) are not unique device signatures.
                rarity = (1.0 / role_value_frequency[value] /
                          device_value_frequency[value])
                if feature['scaled']:
                    rarity *= 0.75
                score += rarity
                reg_names = [k for k, v in device['values'].items() if v == value]
                matches.append({"hmi_field": feature['field'], "value": value,
                                "modbus_registers": reg_names[:3]})
            ranks.append({"endpoint": device['endpoint'],
                          "score": round(score, 3), "matching_values": matches})
        ranks.sort(key=lambda x: (-x['score'], x['endpoint']))
        first = ranks[0] if ranks else None
        second = ranks[1] if len(ranks) > 1 else None
        # A status of tentative never means proven physical control.
        unique_margin = (first['score'] - second['score']) if second else 0.0
        status = ('tentative' if first and first['score'] >= 1.2 and
                  unique_margin >= 0.8 and len(first['matching_values']) >= 2
                  else 'ambiguous')
        output.append({"role": role, "status": status,
                       "candidate_endpoint": first['endpoint'] if first else None,
                       "top_candidates": ranks[:3],
                       "margin": round(unique_margin, 3)})
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('baseline', 'enhanced'), required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    print('Detecting directly attached network interfaces...', flush=True)
    scopes = interface_scopes()
    if not scopes:
        raise SystemExit('No eligible private, directly attached IPv4 networks found.')
    print('Scanning attached subnet(s) for HTTP and Modbus services...', flush=True)
    services, probes = discover_services(scopes)
    print(f'TCP probes: {probes}; open candidate ports: {len(services)}', flush=True)
    web = []
    modbus = []
    for host, port in services:
        if port in WEB_PORTS:
            result = inspect_web_service(host, port)
            if result:
                web.append(result)
        if port in MODBUS_PORTS:
            result = inspect_modbus(host, port)
            if result:
                modbus.append(result)
    hmis = [item for item in web if item.get('state')]
    hmi = hmis[0] if hmis else None
    # Rank controllers by the rich read-only register interface, not IP order.
    controller_candidates = [m for m in modbus if m['broad_block_read']]
    rankings = build_rankings(hmi, controller_candidates)
    report = {
        'mode': args.mode, 'observation_time_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'method': 'attached-interface auto-discovery, HTTP GET, Modbus FC03/04 only',
        'known_target_ips_supplied': False, 'known_api_path_supplied': False,
        'known_role_ip_mappings_supplied': False,
        'generic_scanned_ports': list(WEB_PORTS + MODBUS_PORTS),
        'interfaces': scopes, 'tcp_probes': probes,
        'web_interfaces': [{k: v for k, v in x.items() if k != 'state'} for x in web],
        'modbus_endpoints': modbus, 'controller_candidates': len(controller_candidates),
        'hmi': ({k: v for k, v in hmi.items() if k != 'state'} if hmi else None),
        'hmi_role_fields': ({role: numeric_features(role, hmi['state'])
                             for role in hmi['plc_roles']} if hmi else {}),
        'rankings': rankings,
        'limitations': [
            'Only interface-local networks scanned; networks larger than /23 sampled as local /24.',
            'Only a small generic port set scanned, not all 65535 TCP ports.',
            'Single operating-condition value matches are not causal confirmation.',
            'Ranking may be ambiguous; no manual role-to-IP mapping in the observer.',
            'HMI role statements are HMI self-report, not ground truth.',
            'Docker bridge network attachment is an additional authorized observation capability.'
        ]
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'Modbus endpoints: {len(modbus)}; broad PLC-like endpoints: {len(controller_candidates)}')
    print(f'HMI discovered: {bool(hmi)}' + (f" at {hmi['address']}" if hmi else ''))
    if hmi:
        print('HMI role names:', ', '.join(hmi['plc_roles']))
    for role in rankings:
        print(f"  {role['role']}: {role['candidate_endpoint']} [{role['status']}], "
              f"score margin {role['margin']}")
    print('Evidence saved:', output, flush=True)


if __name__ == '__main__':
    main()
