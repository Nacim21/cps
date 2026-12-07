"""Protocol integration checks using real TCP sockets, with no external packages."""
import socketserver
import struct
import sys
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tool"))
from scan import discover, probe_endpoint
from common import read_register


def exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            raise EOFError("request ended early")
        data.extend(part)
    return bytes(data)


@contextmanager
def modbus_fixture(reply):
    """The fixture records actual bytes received by an independent TCP server."""
    requests = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            header = exact(self.request, 7)
            tid, protocol, length, unit = struct.unpack("!HHHB", header)
            pdu = exact(self.request, length - 1)
            requests.append({"tid": tid, "protocol": protocol,
                             "unit": unit, "pdu": pdu})
            response = reply(tid, unit, pdu)
            if response is not None:
                # Exercise recv_exact: a response can arrive as several TCP reads.
                for chunk in (response[:2], response[2:7], response[7:]):
                    self.request.sendall(chunk)

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    with Server(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield server.server_address[1], requests
        finally:
            server.shutdown()
            thread.join(timeout=2)


def response(tid, unit, pdu):
    return struct.pack("!HHHB", tid, 0, len(pdu) + 1, unit) + pdu


class LiveScannerTests(unittest.TestCase):
    def test_reads_only_and_keeps_physical_meaning_unknown(self):
        def reply(tid, unit, pdu):
            self.assertEqual(pdu[1:], b"\x00\x00\x00\x01")
            return response(tid, unit, bytes([pdu[0], 2, 0x19, 0x7D]))

        with modbus_fixture(reply) as (port, requests):
            result = discover("127.0.0.1/32", str(port), workers=1, rate=30)
        self.assertEqual(len(result["endpoints"]), 1)
        self.assertEqual(result["roles"][0]["role"], "unknown")
        self.assertEqual(result["roles"][0]["physical_role"], "unknown")
        self.assertEqual(result["edges"], [])
        self.assertEqual([r["pdu"][0] for r in requests], [3, 4])
        self.assertTrue(all(r["protocol"] == 0 and r["unit"] == 1 for r in requests))
        self.assertEqual(result["quality"]["requests_attempted"], 2)

    def test_valid_exception_is_evidence_but_not_a_successful_read(self):
        def reply(tid, unit, pdu):
            body = b"\x83\x02" if pdu[0] == 3 else b"\x04\x02\x09\x60"
            return response(tid, unit, body)

        with modbus_fixture(reply) as (port, requests):
            result = probe_endpoint("127.0.0.1", port)
        self.assertTrue(result["confirmed"])
        self.assertEqual([x["status"] for x in result["responses"]],
                         ["exception", "success"])
        self.assertEqual(result["responses"][1]["values"], [2400])
        self.assertEqual(len(requests), 2)

    def test_an_open_tcp_port_with_wrong_transactions_is_not_modbus_evidence(self):
        def reply(tid, unit, pdu):
            return response(tid + 100, unit, bytes([pdu[0], 2, 0, 1]))

        with modbus_fixture(reply) as (port, _):
            result = probe_endpoint("127.0.0.1", port)
        self.assertFalse(result["confirmed"])
        self.assertEqual(result["responses"], [])
        self.assertEqual(len(result["errors"]), 2)

    def test_truncated_reply_does_not_confirm_an_endpoint(self):
        def reply(tid, unit, pdu):
            return response(tid, unit, bytes([pdu[0], 2, 0, 1]))[:-1]

        with modbus_fixture(reply) as (port, _):
            result = probe_endpoint("127.0.0.1", port)
        self.assertFalse(result["confirmed"])
        self.assertEqual(len(result["errors"]), 2)

    def test_write_function_is_refused_before_a_connection(self):
        with self.assertRaisesRegex(ValueError, "Only read"):
            read_register("127.0.0.1", 1, 1, function=6)


if __name__ == "__main__":
    unittest.main()
