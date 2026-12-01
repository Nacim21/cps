#!/usr/bin/env python3
"""Stage P measurement harness for the dam testbed. Pure stdlib, raw Modbus TCP.

Measurement only. Never used on the fuzzer scoring path. Subcommands:
  captures  P1  one exchange per FC + exceptions, hex in/out
  fcsupport P6  which FCs answer, per target
  timing    P3  repeat one read N times, list of elapsed ms
  connrate  P5  connect/send/recv/close at rising rates, outcome counts
  dynamics  P2  passively sample registers over time -> CSV
  revert    P7  read HR0, write a benign in-range value, sample revert
Targets via env: not needed; passed as args.
Prints JSON lines (tag + payload) to stdout.
"""
import socket, sys, time, json, struct, math, random

def now(): return time.monotonic()

def build(unit, pdu, txn=1, proto=0, length=None):
    if length is None:
        length = 1 + len(pdu)   # unit id + PDU
    return struct.pack(">HHH", txn, proto, length) + bytes([unit]) + pdu

def pdu_read(fc, addr, qty):      return bytes([fc]) + struct.pack(">HH", addr, qty)
def pdu_w6(addr, val):            return bytes([6]) + struct.pack(">HH", addr, val)
def pdu_w5(addr, val):            return bytes([5]) + struct.pack(">HH", addr, val)
def pdu_w16(addr, vals):
    bc = 2*len(vals)
    return bytes([16]) + struct.pack(">HH", addr, len(vals)) + bytes([bc]) + b"".join(struct.pack(">H", v) for v in vals)
def pdu_w15(addr, bits):
    nbytes = (len(bits)+7)//8
    by = bytearray(nbytes)
    for i,b in enumerate(bits):
        if b: by[i//8] |= (1 << (i%8))
    return bytes([15]) + struct.pack(">HH", addr, len(bits)) + bytes([nbytes]) + bytes(by)

def recv_adu(sock, resp_timeout, cap=1024):
    """Spec receive loop: read 6 bytes -> length -> read that many more."""
    sock.settimeout(resp_timeout)
    buf = b""
    deadline = now() + resp_timeout
    # read header (6 bytes: txn,proto,len)
    try:
        while len(buf) < 6:
            if now() > deadline: return ("timeout" if not buf else "partial", buf)
            chunk = sock.recv(6 - len(buf))
            if chunk == b"": return ("disconnect", buf)
            buf += chunk
    except socket.timeout:
        return ("timeout" if not buf else "partial", buf)
    except (ConnectionResetError, OSError):
        return ("disconnect", buf)
    length = struct.unpack(">H", buf[4:6])[0]
    total = min(6 + length, cap)
    try:
        while len(buf) < total:
            if now() > deadline: return ("partial", buf)
            chunk = sock.recv(total - len(buf))
            if chunk == b"": return ("disconnect", buf)
            buf += chunk
    except socket.timeout:
        return ("partial", buf)
    except (ConnectionResetError, OSError):
        return ("disconnect", buf)
    return ("complete", buf)

def classify_reply(status, raw):
    """Coarse response_type + exception code."""
    if status != "complete":
        return {"status": status, "response_type": status, "exc": None, "fc": None}
    if len(raw) < 8:
        return {"status": status, "response_type": "malformed", "exc": None, "fc": None}
    fc = raw[7]
    if fc & 0x80:
        exc = raw[8] if len(raw) > 8 else None
        return {"status": status, "response_type": "exception", "exc": exc, "fc": fc & 0x7f}
    return {"status": status, "response_type": "normal", "exc": None, "fc": fc}

def one_shot(host, port, unit, pdu, connect_timeout=2.0, resp_timeout=1.0, txn=1, length=None, raw_adu=None):
    t_conn0 = now()
    try:
        s = socket.create_connection((host, port), timeout=connect_timeout)
    except (OSError, socket.timeout) as e:
        return {"exec": "fuzzer_error" if False else "connect_fail", "err": str(e), "t_elapsed_ms": (now()-t_conn0)*1000}
    try:
        adu = raw_adu if raw_adu is not None else build(unit, pdu, txn=txn, length=length)
        s.sendall(adu)
        t_send = now()
        status, resp = recv_adu(s, resp_timeout)
        t_last = now()
        info = classify_reply(status, resp)
        info["t_elapsed_ms"] = (t_last - t_send)*1000 if status == "complete" else (now()-t_send)*1000
        info["req_hex"] = adu.hex()
        info["resp_hex"] = resp.hex()
        return info
    finally:
        try: s.close()
        except OSError: pass

def emit(tag, payload): print(json.dumps({"tag": tag, **payload}), flush=True)

# ---- subcommands ----

def cmd_captures(host, port, unit):
    # read current HR0 to write it back (benign, near no-op)
    r = one_shot(host, port, unit, pdu_read(3, 0, 1))
    cur = None
    if r.get("response_type") == "normal" and len(bytes.fromhex(r["resp_hex"])) >= 11:
        cur = struct.unpack(">H", bytes.fromhex(r["resp_hex"])[9:11])[0]
    cases = [
        ("FC1_read_coils",      pdu_read(1, 0, 1)),
        ("FC2_read_discrete",   pdu_read(2, 0, 1)),
        ("FC3_read_holding",    pdu_read(3, 0, 1)),
        ("FC4_read_input",      pdu_read(4, 0, 2)),
        ("FC5_write_coil",      pdu_w5(0, 0x0000)),
        ("FC6_write_hr_back",   pdu_w6(0, cur if cur is not None else 0)),
        ("FC15_write_coils",    pdu_w15(0, [0])),
        ("FC16_write_hr_back",  pdu_w16(0, [cur if cur is not None else 0])),
        ("EXC_oor_gate_200",    pdu_w6(0, 200)),       # out-of-range gate -> expect 0x03
        ("EXC_unknown_addr",    pdu_read(3, 500, 1)),  # unknown addr -> expect 0x02
        ("EXC_multi_reg_2",     pdu_read(3, 0, 5)),    # beyond map -> expect 0x02
    ]
    for name, pdu in cases:
        res = one_shot(host, port, unit, pdu)
        emit("capture", {"case": name, "target": f"{host}:{port}", **res})

def cmd_fcsupport(host, port, unit):
    probes = [
        ("FC1", pdu_read(1,0,1)), ("FC2", pdu_read(2,0,1)), ("FC3", pdu_read(3,0,1)),
        ("FC4", pdu_read(4,0,1)), ("FC5", pdu_w5(0,0x0000)), ("FC6", pdu_read(3,0,1)),  # FC6 probed read-only via FC3 proxy; see note
        ("FC7", bytes([7])), ("FC8", bytes([8,0,0,0,0])), ("FC17", bytes([17])),
        ("FC43", bytes([43,14,1,0])),  # read device id, MEI 14, basic, obj 0
        ("FC100", bytes([100,0,0,0,0])), ("FC127", bytes([127,0,0,0,0])),
    ]
    for name, pdu in probes:
        res = one_shot(host, port, unit, pdu)
        emit("fcsupport", {"fc": name, "target": f"{host}:{port}",
                           "response_type": res.get("response_type"), "exc": res.get("exc"),
                           "status": res.get("status")})

def cmd_timing(host, port, unit, n):
    # repeat one valid read; separate connect from send timing
    outs = []
    for i in range(n):
        res = one_shot(host, port, unit, pdu_read(3, 0, 1))
        outs.append(round(res.get("t_elapsed_ms", -1), 4))
        emit("timing_sample", {"i": i, "ms": outs[-1], "rt": res.get("response_type")})
    outs_ok = sorted(x for x in outs if x >= 0)
    if outs_ok:
        def pct(p): return outs_ok[min(len(outs_ok)-1, int(p/100*len(outs_ok)))]
        emit("timing_summary", {"n": len(outs_ok), "min": outs_ok[0], "p50": pct(50),
                                "p90": pct(90), "p99": pct(99), "max": outs_ok[-1],
                                "mean": round(sum(outs_ok)/len(outs_ok),4)})

def cmd_connrate(host, port, unit, rates):
    # for each target rate (conn/s), fire ~2s worth, measure outcomes
    for rate in rates:
        n = max(5, int(rate*2))
        interval = 1.0/rate if rate > 0 else 0
        counts = {}
        t0 = now()
        for i in range(n):
            res = one_shot(host, port, unit, pdu_read(3,0,1), connect_timeout=2.0, resp_timeout=1.0)
            k = res.get("status") or res.get("exec") or res.get("response_type")
            counts[k] = counts.get(k,0)+1
            if interval:
                sl = t0 + (i+1)*interval - now()
                if sl > 0: time.sleep(sl)
        dur = now()-t0
        emit("connrate", {"target_rate": rate, "n": n, "dur_s": round(dur,3),
                          "actual_rate": round(n/dur,2), "outcomes": counts})

def cmd_dynamics(host, port, unit, duration_s, interval_ms):
    # read IR0 (level), IR1 (actual gate), HR0 (gate cmd), DI0 via separate reads
    regs = [("IR0_level", 4, 0), ("IR1_actgate", 4, 1), ("HR0_gatecmd", 3, 0)]
    t_end = now() + duration_s
    prev = {}
    series = {name: [] for name,_,_ in regs}
    while now() < t_end:
        ts = now()
        row = {}
        for name, fc, addr in regs:
            res = one_shot(host, port, unit, pdu_read(fc, addr, 1))
            val = None
            rh = bytes.fromhex(res.get("resp_hex","")) if res.get("resp_hex") else b""
            if res.get("response_type")=="normal" and len(rh)>=11:
                val = struct.unpack(">H", rh[9:11])[0]
            row[name]=val
            series[name].append(val)
        # also DI0
        res = one_shot(host, port, unit, pdu_read(2,0,1))
        rh = bytes.fromhex(res.get("resp_hex","")) if res.get("resp_hex") else b""
        di = rh[9] if (res.get("response_type")=="normal" and len(rh)>=10) else None
        row["DI0_high"]=di
        emit("dyn_sample", {"t": round(ts,3), **row})
        sl = interval_ms/1000.0 - (now()-ts)
        if sl>0: time.sleep(sl)
    # step stats per register
    for name in series:
        vals = [v for v in series[name] if v is not None]
        steps = [abs(vals[i+1]-vals[i]) for i in range(len(vals)-1)]
        steps_sorted = sorted(steps)
        p99 = steps_sorted[min(len(steps_sorted)-1, int(0.99*len(steps_sorted)))] if steps_sorted else None
        emit("dyn_stats", {"reg": name, "n": len(vals),
                           "min": min(vals) if vals else None, "max": max(vals) if vals else None,
                           "nonzero_steps": sum(1 for s in steps if s>0), "total_steps": len(steps),
                           "max_step": max(steps) if steps else None, "p99_step": p99})

def cmd_revert(host, port, unit, settle_s, interval_ms):
    r = one_shot(host, port, unit, pdu_read(3,0,1))
    rh = bytes.fromhex(r.get("resp_hex","")) if r.get("resp_hex") else b""
    cur = struct.unpack(">H", rh[9:11])[0] if (r.get("response_type")=="normal" and len(rh)>=11) else None
    emit("revert_start", {"hr0_before": cur})
    target = 0 if (cur is None or cur > 50) else 100  # benign in-range opposite-ish
    wres = one_shot(host, port, unit, pdu_w6(0, target))
    emit("revert_write", {"wrote": target, "response_type": wres.get("response_type"), "exc": wres.get("exc")})
    t_end = now() + settle_s
    first_revert = None
    while now() < t_end:
        ts = now()
        rr = one_shot(host, port, unit, pdu_read(3,0,1))
        rh = bytes.fromhex(rr.get("resp_hex","")) if rr.get("resp_hex") else b""
        val = struct.unpack(">H", rh[9:11])[0] if (rr.get("response_type")=="normal" and len(rh)>=11) else None
        emit("revert_sample", {"t": round(ts,3), "hr0": val})
        if first_revert is None and val is not None and cur is not None and val != target:
            first_revert = round(ts - (t_end - settle_s), 3)
        sl = interval_ms/1000.0 - (now()-ts)
        if sl>0: time.sleep(sl)
    emit("revert_summary", {"hr0_before": cur, "wrote": target, "first_revert_s": first_revert})

if __name__ == "__main__":
    cmd = sys.argv[1]
    host = sys.argv[2]; port = int(sys.argv[3]); unit = int(sys.argv[4])
    if cmd == "captures":   cmd_captures(host, port, unit)
    elif cmd == "fcsupport":cmd_fcsupport(host, port, unit)
    elif cmd == "timing":   cmd_timing(host, port, unit, int(sys.argv[5]))
    elif cmd == "connrate": cmd_connrate(host, port, unit, [float(x) for x in sys.argv[5].split(",")])
    elif cmd == "dynamics": cmd_dynamics(host, port, unit, float(sys.argv[5]), float(sys.argv[6]))
    elif cmd == "revert":   cmd_revert(host, port, unit, float(sys.argv[5]), float(sys.argv[6]))
    else: print(json.dumps({"error": f"unknown cmd {cmd}"}))
