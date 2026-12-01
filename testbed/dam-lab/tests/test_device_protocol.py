import os
import socket
import subprocess
import sys
import time
from pathlib import Path
import pytest
from pymodbus.client import ModbusTcpClient

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def endpoint():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    yield "127.0.0.1", port

def launch(endpoint):
    host, port = endpoint
    process = subprocess.Popen([sys.executable, "-m", "services.device.main"], cwd=ROOT,
        env=dict(os.environ, MODBUS_HOST=host, MODBUS_PORT=str(port), SIMULATION_STEP="0.1"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Device exited during startup")
        try:
            with socket.create_connection(endpoint, timeout=.1):
                return process
        except OSError:
            time.sleep(.05)
    process.terminate(); process.wait(timeout=5)
    raise RuntimeError("Device failed to start")

@pytest.fixture
def server(endpoint):
    process = launch(endpoint)
    try:
        yield endpoint
    finally:
        process.terminate(); process.wait(timeout=5)

def test_device_read_write_roundtrip(server):
    """Validate field-device I/O used by the PLC, without attack helpers."""
    client = ModbusTcpClient(server[0], port=server[1])
    try:
        assert client.connect()
        assert not client.write_registers(0, [25], slave=1).isError()
        assert client.read_holding_registers(0, count=1, slave=1).registers == [25]
        inputs = client.read_input_registers(0, count=2, slave=1)
        assert not inputs.isError()
        assert len(inputs.registers) == 2
        assert inputs.registers[1] == 25
    finally:
        client.close()


def test_repeated_device_start(endpoint):
    for _ in range(2):
        process = launch(endpoint)
        client = ModbusTcpClient(endpoint[0], port=endpoint[1])
        try:
            assert client.connect()
            response = client.read_input_registers(0, count=2, slave=1)
            assert not response.isError()
            assert response.registers[1] == 0
        finally:
            client.close()
            process.terminate()
            process.wait(timeout=5)
