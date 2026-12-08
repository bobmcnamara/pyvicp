#!/usr/bin/env python3
"""Exercise the out-of-band (OOB) serial poll against a real VICP instrument.

Client._oob_data_request() sends one urgent byte and immediately calls
recv(1, MSG_OOB).  If the instrument's urgent reply has not arrived yet, that
recv can fail (EINVAL / EWOULDBLOCK, platform dependent).  This script measures
how often that happens, so you can decide whether a retry is needed.

Usage:
    python scripts/test_oob_serial_poll.py HOST [--port 1861] [--count 200]
                                           [--timeout 5] [--delay 0]

Exit status: 0 if every test passed, 1 if any failed, 2 if the instrument
does not support VICP v1a (no OOB support, so nothing to test).
"""

import argparse
import importlib.util
import select
import socket
import statistics
import struct
import sys
import time
from collections import Counter
from pathlib import Path


def load_vicpclient():
    try:
        from pyvicp import vicpclient

        return vicpclient
    except Exception:  # noqa: BLE001
        # the package __init__ imports a setuptools-scm generated version.py,
        # which can be missing or fail to parse untagged dev versions
        # (ValueError); vicpclient.py itself doesn't need it, so load it directly
        path = Path(__file__).resolve().parent.parent / "pyvicp" / "vicpclient.py"
        spec = importlib.util.spec_from_file_location("vicpclient", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


vicp = load_vicpclient()


def describe(exc):
    return f"{type(exc).__name__}(errno={getattr(exc, 'errno', None)}): {exc}"


class Session:
    """Owns a Client; can replace it with a fresh connection after a failure."""

    def __init__(self, args):
        self.args = args
        self.client = None
        self.reconnects = 0

    def connect(self):
        self.close()
        a = self.args
        self.client = vicp.Client(
            a.host, a.port, timeout=a.timeout, debug=a.debug, use_oob=True
        )
        # v1a support is only learned from a received header, so do a query
        self.client.send(b"*IDN?")
        idn = bytes(self.client.recv_block()).decode(errors="replace").strip()
        return idn

    def reconnect(self):
        self.reconnects += 1
        time.sleep(0.2)
        return self.connect()

    def close(self):
        if self.client is not None:
            try:
                self.client.close()
            except Exception:  # noqa: BLE001
                pass
            self.client = None


def peer_closed(sock):
    """True if the instrument has closed its end of the connection."""
    old = sock.gettimeout()
    try:
        sock.settimeout(0)
        return sock.recv(1, socket.MSG_PEEK) == b""
    except (BlockingIOError, InterruptedError):
        return False
    except OSError:
        return True
    finally:
        try:
            sock.settimeout(old)
        except OSError:
            pass


def test_basic_poll(sess, count, delay):
    """serial_poll() through the library, one fresh connection per failure."""
    print(f"\n[1] serial_poll() x{count} via Client (reconnect after any error)")
    sess.reconnect()
    results, errors, latencies, events = Counter(), Counter(), [], []
    t_start = time.perf_counter()
    for i in range(count):
        t0 = time.perf_counter()
        try:
            stb = sess.client.serial_poll()
        except Exception as exc:  # noqa: BLE001 - classify everything
            msg = describe(exc)
            errors[msg] += 1
            closed = peer_closed(sess.client._socket)
            if len(events) < 15:
                events.append(
                    f"poll #{i} t={t0 - t_start:.2f}s after "
                    f"{(time.perf_counter() - t0) * 1000:.0f} ms: {msg} "
                    f"(peer closed: {closed})"
                )
            try:
                sess.reconnect()
            except Exception as exc2:  # noqa: BLE001
                print(f"    cannot reconnect: {describe(exc2)}")
                break
        else:
            latencies.append((time.perf_counter() - t0) * 1000)
            results[stb] += 1
        if delay:
            time.sleep(delay)

    print(f"    ok={sum(results.values())} failed={sum(errors.values())}")
    for stb, n in sorted(results.items()):
        print(f"    STB 0x{stb:02x}: {n}")
    for msg, n in errors.most_common():
        print(f"    ERROR x{n}: {msg}")
    if events:
        print("    first failures in order:")
        for e in events:
            print(f"      {e}")
    if latencies:
        print(
            f"    latency ms: min={min(latencies):.2f} "
            f"median={statistics.median(latencies):.2f} max={max(latencies):.2f}"
        )
    return not errors


def test_poll_with_query_pending(sess):
    """OOB poll must work while a normal response is still unread."""
    print("\n[2] serial_poll() while a query response is pending")
    sess.reconnect()
    try:
        sess.client.send(b"*IDN?")
        stb = sess.client.serial_poll()
        reply = sess.client.recv_block()
    except Exception as exc:  # noqa: BLE001
        print(f"    FAIL: {describe(exc)}")
        return False
    print(f"    STB 0x{stb:02x}; pending reply still intact: {bytes(reply)[:40]!r}")
    return len(reply) > 0


def _raw_oob_trial(sess, count, wait_for_urgent):
    """Send OOB 'S' ourselves and read the reply on a non-blocking socket.

    wait_for_urgent=False: recv immediately (what Client does today).
    wait_for_urgent=True:  select() on the exceptional-condition set first,
                           which is how urgent data is signalled.
    """
    sess.reconnect()
    sock = sess.client._socket
    sock.settimeout(0)
    ok, not_ready, never, lost = 0, 0, 0, 0
    wait_ms = []
    for _ in range(count):
        try:
            sock.sendall(struct.pack("!b", ord("S")), socket.MSG_OOB)
        except OSError:
            lost += 1
            sess.reconnect()
            sock = sess.client._socket
            sock.settimeout(0)
            continue
        t0 = time.perf_counter()
        first_try = True
        deadline = t0 + 2.0
        if wait_for_urgent:
            select.select([], [], [sock], 2.0)
        while True:
            try:
                sock.recv(1, socket.MSG_OOB)
            except OSError:
                if first_try:
                    not_ready += 1
                    first_try = False
                if time.perf_counter() > deadline:
                    never += 1
                    break
                time.sleep(0.0005)
                continue
            if first_try:
                ok += 1
            else:
                wait_ms.append((time.perf_counter() - t0) * 1000)
            break
    print(
        f"    ready first try={ok} not ready first try={not_ready} "
        f"never arrived={never} connection lost={lost}"
    )
    if wait_ms:
        print(
            f"    extra wait when not ready (ms): "
            f"median={statistics.median(wait_ms):.2f} max={max(wait_ms):.2f}"
        )
    return never == 0 and lost == 0


def test_raw_race(sess, count):
    print(f"\n[3] raw OOB, immediate recv(MSG_OOB) x{count}")
    return _raw_oob_trial(sess, count, wait_for_urgent=False)


def test_raw_select(sess, count):
    print(f"\n[4] raw OOB, select() on exceptfds before recv x{count}")
    return _raw_oob_trial(sess, count, wait_for_urgent=True)


def test_oob_diagnose(sess):
    """Where does the reply to an OOB 'S' go, if anywhere?

    Waits on readable AND exceptional conditions together and reports which
    fired, peeking at any in-band data.  Repeated with SO_OOBINLINE enabled,
    which delivers urgent bytes in the normal stream.
    """
    print("\n[5] where does the OOB reply go? (select on read + except, 3 s)")
    found = False
    for inline in (False, True):
        sess.reconnect()
        sock = sess.client._socket
        sock.settimeout(0)
        if inline:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_OOBINLINE, 1)
        try:
            sock.sendall(struct.pack("!b", ord("S")), socket.MSG_OOB)
        except OSError as exc:
            print(f"    OOBINLINE={inline}: send failed: {describe(exc)}")
            continue
        t0 = time.perf_counter()
        r, _, x = select.select([sock], [], [sock], 3.0)
        dt = (time.perf_counter() - t0) * 1000
        line = f"    OOBINLINE={inline}: readable={bool(r)} exceptional={bool(x)} after {dt:.0f} ms"
        if r:
            try:
                data = sock.recv(64, socket.MSG_PEEK)
                line += f"; in-band bytes: {data.hex(' ')}"
                found = found or bool(data)
            except OSError as exc:
                line += f"; peek failed: {describe(exc)}"
        if x:
            try:
                b = sock.recv(1, socket.MSG_OOB)
                line += f"; urgent byte: {b.hex()}"
                found = True
            except OSError as exc:
                line += f"; urgent recv failed: {describe(exc)}"
        print(line)
    if not found:
        print("    -> the instrument never answered the OOB request")
    return found


def test_inband_poll(sess, count=5):
    """Baseline: in-band serial poll (request flag 0x04) works on any VICP."""
    print(f"\n[6] in-band serial poll x{count} (forces the non-OOB path)")
    sess.reconnect()
    c = sess.client
    saved = c._vicpversion1a_supported
    stbs, errors, lat = [], Counter(), []
    try:
        for _ in range(count):
            c._vicpversion1a_supported = False
            t0 = time.perf_counter()
            try:
                stbs.append(c.serial_poll())
                lat.append((time.perf_counter() - t0) * 1000)
            except Exception as exc:  # noqa: BLE001
                errors[describe(exc)] += 1
                break
    finally:
        c._vicpversion1a_supported = saved
    print(f"    ok={len(stbs)} STBs={[f'0x{b:02x}' for b in stbs]}")
    for msg, n in errors.items():
        print(f"    ERROR x{n}: {msg}")
    if lat:
        print(f"    latency ms: median={statistics.median(lat):.2f} max={max(lat):.2f}")
    return not errors


def test_first_poll_on_fresh_connection(sess, count=10):
    """Does an in-band poll get answered on a brand-new connection?

    Some firmware (WaveRunner HRO 66Zi, 11.7.0) ignores a poll that is the
    first message on a connection.  Client.serial_poll() works around that by
    sending *IDN? first, so both forms are expected to be answered.  Failures
    are listed with the stage that failed: if the connection was still
    unprimed the *IDN? reply never arrived, otherwise the poll itself was not
    answered.
    """
    print(f"\n[7] in-band poll on a fresh connection x{count}: first message vs after *IDN?")
    a = sess.args
    ok_all = True
    for label, query_first in (("poll first", False), ("*IDN? then poll", True)):
        answered, latencies, failures = 0, [], []
        for i in range(count):
            t0 = time.perf_counter()
            c = None
            try:
                c = vicp.Client(a.host, a.port, timeout=2.0, use_oob=False)
                if query_first:
                    c.send(b"*IDN?")
                    c.recv_block()
                t0 = time.perf_counter()
                c.serial_poll()
                latencies.append((time.perf_counter() - t0) * 1000)
                answered += 1
            except Exception as exc:  # noqa: BLE001 - a timeout is the interesting case
                stage = "unknown"
                if c is not None:
                    stage = "poll" if c._connection_primed else "*IDN? or earlier"
                failures.append(
                    f"#{i}: {type(exc).__name__} after "
                    f"{(time.perf_counter() - t0) * 1000:.0f} ms, stage: {stage}"
                )
            finally:
                if c is not None:
                    c.close()
            time.sleep(0.3)
        line = f"    {label:16s}: answered {answered}/{count}"
        if latencies:
            line += f", median {statistics.median(latencies):.1f} ms, max {max(latencies):.1f} ms"
        print(line)
        for f in failures:
            print(f"      FAILED {f}")
        ok_all = ok_all and answered == count
    return ok_all


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("host")
    ap.add_argument("--port", type=int, default=vicp.SERVER_PORT_NUM)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--delay", type=float, default=0.0, help="sleep between polls (s)")
    ap.add_argument(
        "--fresh-count", type=int, default=10, help="attempts per mode in test 7"
    )
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    sess = Session(args)
    try:
        print("IDN:", sess.connect())
        if not sess.client._vicpversion1a_supported:
            print("Instrument does not support VICP v1a; OOB serial poll N/A.")
            return 2
        print("VICP v1a supported; platform:", sys.platform)

        results = {
            "basic poll": test_basic_poll(sess, args.count, args.delay),
            "poll with pending query": test_poll_with_query_pending(sess),
            "raw OOB race": test_raw_race(sess, args.count),
            "raw OOB with select": test_raw_select(sess, args.count),
            "OOB reply diagnosis": test_oob_diagnose(sess),
            "in-band serial poll": test_inband_poll(sess),
            "first poll on fresh connection": test_first_poll_on_fresh_connection(sess, args.fresh_count),
        }
    finally:
        sess.close()

    print(f"\nSummary (reconnects: {sess.reconnects}):")
    for name, ok in results.items():
        print(f"    {'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
