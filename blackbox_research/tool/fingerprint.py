#!/usr/bin/env python3
"""External-client Modbus fingerprinting. No PLC source, configuration, writes, or passive taps.

Input is ONLY a previous read-only scanner inventory. Unsupported/undisclosed roles stay unknown.
"""
import argparse
from datetime import datetime, timezone
import html
import ipaddress
import json
from pathlib import Path
import socket
import struct
import time

from common import recv_exact, save_json

# Modbus 01-04 are read-only. These bounded, protocol-generic addresses do not
# encode a dam register map or knowledge of any particular device.
READ_FUNCTIONS = (1, 2, 3, 4)
ADDRESSES = (0, 1, 2, 4, 8, 16)


def exchange(ip, port, unit, request_pdu, timeout=0.6, transaction=1):
    """One standard Modbus TCP request; validate the entire ADU before decoding."""
    message = struct.pack('!HHHB', transaction, 0, len(request_pdu) + 1, unit) + request_pdu
    with socket.create_connection((ip, port), timeout=timeout) as client:
        client.settimeout(timeout)
        client.sendall(message)
        header = recv_exact(client, 7)
        tid, protocol, length, response_unit = struct.unpack('!HHHB', header)
        if tid != transaction or protocol != 0 or response_unit != unit or not 2 <= length <= 254:
            raise ValueError('Invalid Modbus response header')
        pdu = recv_exact(client, length - 1)
    function = request_pdu[0]
    if len(pdu) == 2 and pdu[0] == (function | 0x80):
        return {'status': 'exception', 'exception_code': pdu[1]}
    if not pdu or pdu[0] != function:
        raise ValueError('Unexpected Modbus response function')
    return {'status': 'success', 'pdu': pdu}


def read_value(ip, port, unit, function, address, timeout, transaction):
    pdu = struct.pack('!BHH', function, address, 1)
    try:
        reply = exchange(ip, port, unit, pdu, timeout, transaction)
        if reply['status'] == 'exception':
            return reply
        data = reply['pdu']
        if len(data) < 3 or data[1] != len(data) - 2:
            raise ValueError('Invalid Modbus read byte count')
        if function in (1, 2) and len(data) == 3:
            return {'status': 'success', 'value': int(bool(data[2] & 1))}
        if function in (3, 4) and len(data) == 4:
            return {'status': 'success', 'value': struct.unpack('!H', data[2:4])[0]}
        raise ValueError('Invalid Modbus read payload length')
    except (OSError, ValueError) as exc:
        return {'status': 'error', 'detail': str(exc)[:120]}


def device_id(ip, port, unit, timeout=0.6):
    """Modbus Read Device Identification (FC43 / MEI 14, basic stream)."""
    try:
        reply = exchange(ip, port, unit, bytes((43, 14, 1, 0)), timeout, 700)
        if reply['status'] == 'exception':
            return reply
        pdu = reply['pdu']
        if len(pdu) < 7 or pdu[1] != 14:
            raise ValueError('Unexpected device-identification reply')
        count = pdu[6]
        cursor = 7
        objects = {}
        for _ in range(count):
            if cursor + 2 > len(pdu):
                raise ValueError('Truncated device-identification object')
            code, width = pdu[cursor], pdu[cursor + 1]
            cursor += 2
            if cursor + width > len(pdu):
                raise ValueError('Truncated device-identification value')
            raw = pdu[cursor:cursor + width]
            cursor += width
            objects[str(code)] = ''.join(chr(ch) if 32 <= ch <= 126 else '?' for ch in raw)
        if cursor != len(pdu):
            raise ValueError('Trailing bytes in device-identification reply')
        return {'status': 'success', 'objects': objects,
                'more_follows': bool(pdu[4]), 'conformity_level': pdu[3]}
    except (OSError, ValueError) as exc:
        return {'status': 'error', 'detail': str(exc)[:120]}


def classify(identity):
    """Classify ONLY on explicit self-reported device-identification words."""
    if identity.get('status') != 'success':
        return {'type': 'unknown', 'physical_purpose': 'unknown',
                'evidence': ['Device did not provide usable identifying strings']}
    values = identity.get('objects', {})
    descriptions = ' '.join(values.values()).lower()
    if 'plc' in descriptions or 'programmable logic controller' in descriptions:
        device_type = 'self_reported_plc'
    elif 'sensor' in descriptions or 'transducer' in descriptions:
        device_type = 'self_reported_sensor'
    elif 'actuator' in descriptions:
        device_type = 'self_reported_actuator'
    else:
        device_type = 'unknown'
    return {'type': device_type, 'physical_purpose': 'unknown',
            'evidence': ['Based only on unverified Modbus device-identification strings; no role inference from IP address, port, or lab files']}


def read_inventory(path):
    inventory = json.loads(Path(path).read_text())
    if inventory.get('mode') != 'active_queries' or inventory.get('schema_version') != 1:
        raise ValueError('Expected the external-only scanner inventory (active_queries)')
    subnet = ipaddress.ip_network(inventory['priors']['subnet'], strict=True)
    if subnet.version != 4 or not subnet.is_private or subnet.num_addresses > 256:
        raise ValueError('Only the authorized private lab subnet is supported')
    ports = set(inventory['priors']['candidate_ports'])
    endpoints = inventory.get('endpoints', [])
    if not isinstance(endpoints, list) or len(endpoints) > 64:
        raise ValueError('Inventory must contain at most 64 discovered endpoints')
    unique = set()
    checked = []
    for item in endpoints:
        ip, port, unit = str(item['ip']), item['port'], item['unit']
        if ipaddress.ip_address(ip) not in subnet or port not in ports or not 0 <= unit <= 255:
            raise ValueError('Inventory endpoint outside the declared scan scope')
        key = (ip, port, unit)
        if key in unique:
            continue
        unique.add(key)
        checked.append({'ip': ip, 'port': port, 'unit': unit})
    return checked, inventory['priors']


def collect(inventory_path, rate=8, timeout=0.6):
    endpoints, priors = read_inventory(inventory_path)
    interval = 1 / rate
    next_time = time.monotonic()
    def pause():
        nonlocal next_time
        now = time.monotonic()
        if now < next_time:
            time.sleep(next_time - now)
        next_time = max(time.monotonic(), next_time) + interval
    records = []
    for endpoint in endpoints:
        ip, port, unit = endpoint['ip'], endpoint['port'], endpoint['unit']
        pause()
        ident = device_id(ip, port, unit, timeout)
        probes = []
        for function in READ_FUNCTIONS:
            for address in ADDRESSES:
                pause()
                reading = read_value(ip, port, unit, function, address, timeout,
                                     1000 + function * 100 + address)
                probes.append({'function': function, 'address': address, **reading})
        accessible = [p for p in probes if p['status'] == 'success']
        records.append({**endpoint, 'device_identification': ident,
                        'classification': classify(ident),
                        'register_probes': probes,
                        'readable_count': len(accessible),
                        'readable_examples': accessible[:24]})
        print('{}:{} - identification={}, readable probe results={}, type={}'.format(
            ip, port, ident['status'], len(accessible), records[-1]['classification']['type']), flush=True)
    return {'schema_version': 1, 'kind': 'independent_modbus_fingerprint',
            'created_utc': datetime.now(timezone.utc).isoformat(),
            'prior_knowledge': priors, 'probed_addresses': list(ADDRESSES),
            'probed_read_functions': list(READ_FUNCTIONS),
            'tested_modbus_device_id': True,
            'endpoints': records,
            'summary': {'endpoints_examined': len(records),
                        'self_reported_plcs': sum(r['classification']['type'] == 'self_reported_plc' for r in records),
                        'unknown_types': sum(r['classification']['type'] == 'unknown' for r in records)},
            'peer_links': [],
            'limitations': [
                'The tool had only the declared subnet, candidate ports, unit ID, and its own earlier scan results.',
                'A Modbus endpoint is not necessarily one distinct physical device.',
                'Read function support and register numbers alone cannot prove PLC versus field-device status.',
                'Device-identification strings are self-reported and can be absent, incorrect, or spoofed.',
                'No physical function is inferred from raw register numbers or values.',
                'Connections between other peers cannot be confirmed from the tool\'s own client/server traffic.',
                'Only 6 sparse register addresses were sampled, not the full register map.',
                'No Modbus writes, passive network taps, source/config files, or examiner answers were used.'
            ]}


def render_html(data):
    rows = []
    for item in data['endpoints']:
        ident = item['device_identification']
        names = ', '.join('{}={}'.format(k, v) for k, v in ident.get('objects', {}).items())
        examples = ', '.join('FC{}:{}={}'.format(p['function'], p['address'], p['value'])
                             for p in item['readable_examples'][:8])
        rows.append('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
            html.escape('{}:{}'.format(item['ip'], item['port'])),
            html.escape(item['classification']['type']),
            html.escape(ident['status'] + (' - ' + names if names else '')),
            item['readable_count'], html.escape(examples or 'None')))
    title = 'External-only Modbus device fingerprints'
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>{}</title>'
            '<style>body{{font:16px/1.5 system-ui;max-width:1100px;margin:35px auto;padding:0 15px}}'
            'table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:8px;text-align:left;vertical-align:top}}'
            'tr:nth-child(even){{background:#f6f7f9}}code{{overflow-wrap:anywhere}}</style>'
            '<h1>{}</h1><p>Only the tool\'s own read-only Modbus replies. No packet captures or examiner information.</p>'
            '<p><b>Endpoints examined:</b> {}. <b>Self-reported PLCs:</b> {}. <b>Unknown types:</b> {}.</p>'
            '<table><tr><th>Endpoint</th><th>Device type</th><th>Device ID response</th>'
            '<th>Readable address probes</th><th>Sample raw values (not interpreted)</th></tr>{}</table>'
            '<p><b>Not established:</b> True PLC count, physical functions, or PLC-to-device communication relationships. '
            'Raw register values alone do not establish their meaning.</p>'
            '<p>Review <code>fingerprints.json</code> for evidence and errors for each probe.</p></html>').format(
                html.escape(title), html.escape(title), data['summary']['endpoints_examined'],
                data['summary']['self_reported_plcs'], data['summary']['unknown_types'], ''.join(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--html', required=True)
    parser.add_argument('--rate', type=float, default=8)
    parser.add_argument('--timeout', type=float, default=0.6)
    args = parser.parse_args()
    if not 0.5 <= args.rate <= 12 or not 0.1 <= args.timeout <= 2:
        parser.error('Use --rate 0.5..12 and --timeout 0.1..2')
    try:
        data = collect(args.inventory, args.rate, args.timeout)
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    save_json(args.out, data)
    Path(args.html).write_text(render_html(data))
    print('Finished. Examined {} endpoints; no write requests sent.'.format(len(data['endpoints'])), flush=True)


if __name__ == '__main__':
    main()
