"""Small protocol helpers. No knowledge of the dam, device roles, or address map."""
import json
import socket
import struct
from pathlib import Path


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    temp.replace(path)


def recv_exact(sock, length):
    data = bytearray()
    while len(data) < length:
        part = sock.recv(length - len(data))
        if not part:
            raise ValueError("Connection closed before the complete response")
        data.extend(part)
    return bytes(data)


def read_register(ip, port, unit, function=3, address=0, timeout=0.7, transaction=1):
    """Send one legal read, never a write; even a valid exception proves Modbus."""
    if function not in (3, 4):
        raise ValueError("Only read functions 3 and 4 are implemented")
    request_pdu = struct.pack("!BHH", function, address, 1)
    request = struct.pack("!HHHB", transaction, 0, len(request_pdu) + 1, unit) + request_pdu
    with socket.create_connection((ip, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request)
        header = recv_exact(sock, 7)
        tid, protocol, length, response_unit = struct.unpack("!HHHB", header)
        if tid != transaction or protocol != 0 or response_unit != unit or not 2 <= length <= 254:
            raise ValueError("Invalid Modbus response header")
        pdu = recv_exact(sock, length - 1)
    if len(pdu) == 2 and pdu[0] == (function | 0x80) and pdu[1] in (1, 2, 3, 4, 5, 6, 8, 10, 11):
        return {"function": function, "address": address, "status": "exception", "exception_code": pdu[1]}
    if len(pdu) == 4 and pdu[0] == function and pdu[1] == 2:
        return {"function": function, "address": address, "status": "success", "values": [struct.unpack("!H", pdu[2:])[0]]}
    raise ValueError("Unexpected Modbus function or response length")
