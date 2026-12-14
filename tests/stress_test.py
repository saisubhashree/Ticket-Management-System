#!/usr/bin/env python3
"""Bookmark'd stress, concurrency and load test harness.

The harness starts a private server on an ephemeral port with a temporary
SQLite database, drives concurrent booking / waitlist / cancellation / restore
/ check-in traffic at it, fuzzes the HTTP API, saturates the 500-entry history
buffer, checks end-to-end invariants (and the SQLite file directly), verifies
SSE fan-out and finally measures read throughput and latency percentiles.

Usage:
    python3 tests/stress_test.py
    python3 tests/stress_test.py --requests 5000 --workers 48
    python3 tests/stress_test.py --base-url http://127.0.0.1:8000 --no-reset
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


class Failure(Exception):
    pass


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = (len(ordered) - 1) * p
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def latency_stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    return {
        "min": min(values),
        "mean": statistics.fmean(values),
        "p50": percentile(values, 0.50),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "max": max(values),
    }


def fmt_ms(seconds: float) -> str:
    return f"{seconds * 1000:.1f} ms"


class Result:
    __slots__ = ("status", "json", "text", "error", "elapsed")

    def __init__(self, status: int, payload, text: str, error: str | None, elapsed: float):
        self.status = status
        self.json = payload
        self.text = text
        self.error = error
        self.elapsed = elapsed

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def error_code(self) -> str:
        if isinstance(self.json, dict):
            error = self.json.get("error")
            if isinstance(error, dict):
                return str(error.get("code") or "")
        return ""


class Api:
    def __init__(self, base_url: str, timeout: float = 15.0):
        parsed = urlsplit(base_url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("base URL must be http:// or https://")
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self.scheme = parsed.scheme
        self.timeout = timeout

    def connection(self) -> HTTPConnection:
        klass = HTTPSConnection if self.scheme == "https" else HTTPConnection
        return klass(self.host, self.port, timeout=self.timeout)

    def request(
        self,
        method: str,
        path: str,
        body=None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Result:
        started = time.perf_counter()
        conn = self.connection()
        if timeout is not None:
            conn.timeout = timeout
        try:
            request_headers = {"Accept": "application/json", **(headers or {})}
            data = None
            if raw_body is not None:
                data = raw_body
            elif body is not None:
                data = json.dumps(body).encode("utf-8")
                request_headers.setdefault("Content-Type", "application/json")
            conn.request(method, path, body=data, headers=request_headers)
            response = conn.getresponse()
            raw = response.read()
            elapsed = time.perf_counter() - started
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except Exception:
                payload = None
            return Result(response.status, payload, raw.decode("utf-8", errors="replace"), None, elapsed)
        except Exception as exc:  # noqa: BLE001 - transport failures are data too
            return Result(0, None, "", f"{type(exc).__name__}: {exc}", time.perf_counter() - started)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def get(self, path: str) -> Result:
        return self.request("GET", path)

    def post(self, path: str, body=None) -> Result:
        return self.request("POST", path, body=body if body is not None else {})

    def delete(self, path: str) -> Result:
        return self.request("DELETE", path)


def person_payload(name: str, email: str, *, age: int = 30, seat_no=None, promo_code=None):
    payload = {
        "name": name,
        "age": age,
        "email": email,
        "phone": "+1 555 010 2030",
    }
    if seat_no is not None:
        payload["seat_no"] = seat_no
    if promo_code:
        payload["promo_code"] = promo_code
    return payload


# ---------------------------------------------------------------------------
# Scenario bookkeeping
# ---------------------------------------------------------------------------


class Scenario:
    def __init__(self, key: str, title: str, description: str = ""):
        self.key = key
        self.title = title
        self.description = description
        self.started = time.perf_counter()
        self.duration = 0.0
        self.requests = 0
        self.statuses: Counter[str] = Counter()
        self.error_codes: Counter[str] = Counter()
        self.transport_errors = 0
        self.server_errors = 0
        self.latencies: list[float] = []
        self.checks: list[dict] = []
        self.fatal: str | None = None
        self.notes: list[str] = []

    def record(self, result: Result, note: str | None = None) -> Result:
        self.requests += 1
        self.statuses[str(result.status)] += 1
        self.latencies.append(result.elapsed)
        if result.error:
            self.transport_errors += 1
        if result.status >= 500:
            self.server_errors += 1
        code = result.error_code()
        if code:
            self.error_codes[code] += 1
        if note:
            self.notes.append(note)
        return result

    def record_many(self, results: list[Result]) -> None:
        for result in results:
            self.record(result)

    def check(self, label: str, condition: bool, detail: str = "") -> bool:
        self.checks.append({"label": label, "ok": bool(condition), "detail": detail})
        return bool(condition)

    def require(self, label: str, condition: bool, detail: str = "") -> None:
        if not self.check(label, condition, detail):
            raise Failure(label + (f": {detail}" if detail else ""))

    @property
    def passed(self) -> bool:
        return self.fatal is None and all(check["ok"] for check in self.checks) and self.server_errors == 0

    def finish(self) -> None:
        self.duration = time.perf_counter() - self.started


# ---------------------------------------------------------------------------
# SSE client used by the fan-out scenario
# ---------------------------------------------------------------------------


class SSEClient(threading.Thread):
    def __init__(self, host: str, port: int):
        super().__init__(daemon=True)
        self.host = host
        self.port = port
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.updates: list[str] = []
        self.lock = threading.Lock()
        self.socket: socket.socket | None = None
        self.error: str | None = None

    def run(self) -> None:
        try:
            self.socket = socket.create_connection((self.host, self.port), timeout=5)
            self.socket.settimeout(0.5)
            self.socket.sendall(
                b"GET /api/stream HTTP/1.1\r\nHost: localhost\r\n"
                b"Accept: text/event-stream\r\nConnection: close\r\n\r\n"
            )
            buffer = b""
            headers_done = False
            while not self.stop_event.is_set():
                try:
                    chunk = self.socket.recv(8192)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buffer += chunk
                if not headers_done and b"\r\n\r\n" in buffer:
                    _, buffer = buffer.split(b"\r\n\r\n", 1)
                    headers_done = True
                while headers_done and b"\n\n" in buffer:
                    block, buffer = buffer.split(b"\n\n", 1)
                    text = block.decode("utf-8", errors="replace")
                    if "event: hello" in text:
                        self.ready.set()
                    elif "event: update" in text:
                        with self.lock:
                            self.updates.append(text)
                        self.ready.set()
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            if self.socket is not None:
                try:
                    self.socket.close()
                except OSError:
                    pass

    def stop(self) -> None:
        self.stop_event.set()
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass

    def wait_for_update(self, timeout: float = 8.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                if self.updates:
                    return True
            time.sleep(0.05)
        return False


# ---------------------------------------------------------------------------
# The harness
# ---------------------------------------------------------------------------


class StressHarness:
    def __init__(self, args):
        self.args = args
        self.scenarios: list[Scenario] = []
        self.proc: subprocess.Popen | None = None
        self.tempdir: tempfile.TemporaryDirectory | None = None
        self.db_path: str | None = None
        self.base_url = args.base_url.rstrip("/") if args.base_url else None
        self.api: Api | None = None
        self.started_at = time.perf_counter()
        self.env_info = {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "server": "",
            "database": "",
        }

    # -- lifecycle ---------------------------------------------------------

    def find_free_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def start_server(self) -> None:
        if self.base_url:
            self.api = Api(self.base_url)
            self.env_info["server"] = f"external · {self.base_url}"
            self.env_info["database"] = "external (not inspected directly)"
            self.verify_server()
            return

        self.tempdir = tempfile.TemporaryDirectory(prefix="bookmarkd-stress-")
        self.db_path = os.path.join(self.tempdir.name, "stress.db")
        port = self.find_free_port()
        self.base_url = f"http://127.0.0.1:{port}"
        self.api = Api(self.base_url)
        cmd = [
            sys.executable,
            str(ROOT / "app.py"),
            "--host", "127.0.0.1",
            "--port", str(port),
            "--db", self.db_path,
            "--quiet",
        ]
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.time() + 20
        last_error = ""
        while time.time() < deadline:
            if self.proc.poll() is not None:
                stderr = self.proc.stderr.read().decode(errors="replace") if self.proc.stderr else ""
                raise RuntimeError(f"server exited during startup:\n{stderr}")
            result = self.api.get("/api/health")
            if result.status == 200:
                self.env_info["server"] = f"spawned · {self.base_url} (pid {self.proc.pid})"
                self.env_info["database"] = self.db_path
                return
            last_error = result.error or f"HTTP {result.status}"
            time.sleep(0.1)
        raise RuntimeError(f"server did not become healthy: {last_error}")

    def verify_server(self) -> None:
        if not self.api:
            raise RuntimeError("API client is not initialised")
        result = self.api.get("/api/health")
        if result.status != 200:
            raise RuntimeError(f"server health check failed: HTTP {result.status} {result.error or ''}")

    def stop_server(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
            if self.proc.stderr is not None:
                self.proc.stderr.close()
        if self.tempdir is not None:
            self.tempdir.cleanup()

    def run_scenario(self, key: str, title: str, description: str, func) -> Scenario:
        scenario = Scenario(key, title, description)
        self.scenarios.append(scenario)
        print(f"\n▸ {title}")
        print(f"  {description}")
        try:
            func(scenario)
        except Failure as exc:
            scenario.fatal = str(exc)
        except Exception as exc:  # noqa: BLE001
            scenario.fatal = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
        finally:
            scenario.finish()
        verdict = "PASS" if scenario.passed else "FAIL"
        rate = scenario.requests / scenario.duration if scenario.duration else 0.0
        print(
            f"  {verdict} · {scenario.requests} requests · {scenario.duration:.2f}s "
            f"({rate:.1f} req/s) · 5xx {scenario.server_errors} · transport {scenario.transport_errors}"
        )
        for check in scenario.checks:
            print(f"    {'✓' if check['ok'] else '✗'} {check['label']}"
                  + (f" — {check['detail']}" if check["detail"] else ""))
        if scenario.fatal:
            print(f"    ✗ fatal: {scenario.fatal}")
        return scenario

    # -- shared checks -----------------------------------------------------

    def check_invariants(self, scenario: Scenario, *, direct_db: bool = True) -> dict:
        api = self.api
        assert api is not None
        seats_result = api.get("/api/seats")
        dashboard_result = api.get("/api/dashboard")
        tickets_result = api.get("/api/tickets?limit=500")
        stack_result = api.get("/api/stack")
        waitlist_result = api.get("/api/waitlist")
        history_result = api.get("/api/history?limit=500")
        for label, result in (
            ("seats endpoint", seats_result),
            ("dashboard endpoint", dashboard_result),
            ("tickets endpoint", tickets_result),
            ("stack endpoint", stack_result),
            ("waitlist endpoint", waitlist_result),
            ("history endpoint", history_result),
        ):
            scenario.record(result)
            scenario.require(label, result.status == 200, f"HTTP {result.status} {result.error or ''}")

        seats = seats_result.json
        dashboard = dashboard_result.json
        tickets = tickets_result.json["tickets"]
        stack = stack_result.json
        waitlist = waitlist_result.json
        history = history_result.json

        summary = seats["summary"]
        scenario.require("20 seats are returned", len(seats["seats"]) == 20)
        scenario.require(
            "seat labels are A1..D5",
            [seat["seat_label"] for seat in seats["seats"]]
            == ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3", "B4", "B5",
                "C1", "C2", "C3", "C4", "C5", "D1", "D2", "D3", "D4", "D5"],
        )
        scenario.require(
            "seat states are consistent",
            summary["confirmed"] + summary["checked_in"] == summary["occupied"]
            and summary["occupied"] + summary["available"] == 20,
            f"confirmed={summary['confirmed']} checked_in={summary['checked_in']} "
            f"occupied={summary['occupied']} available={summary['available']}",
        )

        active = [ticket for ticket in tickets if ticket["status"] != "cancelled"]
        cancelled = [ticket for ticket in tickets if ticket["status"] == "cancelled"]
        active_seats = [ticket["seat_no"] for ticket in active]
        scenario.require("active ticket count matches seats", len(active) == summary["occupied"])
        scenario.require("no seat is double-booked", len(set(active_seats)) == len(active_seats))
        scenario.require("ticket ids are unique", len({ticket["ticket_id"] for ticket in tickets}) == len(tickets))
        scenario.require(
            "every occupied seat belongs to an active ticket",
            {seat["seat_no"] for seat in seats["seats"] if seat["status"] == "occupied"} == set(active_seats),
        )
        occupied_seat_ticket_ids = {
            seat["ticket_id"] for seat in seats["seats"] if seat["status"] == "occupied"
        }
        scenario.require(
            "occupied seats reference their ticket",
            occupied_seat_ticket_ids == {ticket["ticket_id"] for ticket in active},
        )

        scenario.require("stack depth is within capacity", stack["depth"] <= stack["capacity"] == 20)
        scenario.require("stack depth equals cancelled tickets", stack["depth"] == len(cancelled))
        scenario.require(
            "every stack entry maps to a cancelled ticket",
            {entry["ticket_id"] for entry in stack["entries"]} == {ticket["ticket_id"] for ticket in cancelled},
        )
        scenario.require(
            "waitlist is within capacity and unique",
            waitlist["count"] <= waitlist["capacity"] == 15
            and len({entry["email"] for entry in waitlist["entries"]}) == waitlist["count"],
            f"count={waitlist['count']}",
        )
        scenario.require(
            "waitlist positions are sequential",
            [entry["position"] for entry in waitlist["entries"]] == list(range(1, waitlist["count"] + 1)),
        )
        scenario.require(
            "history stays within 500 records",
            history["total_all"] <= history["capacity"] == 500,
            f"records={history['total_all']}",
        )
        scenario.require("history page size matches total", len(history["entries"]) == history["total_all"])
        scenario.require(
            "history is ordered newest first",
            all(
                history["entries"][index]["id"] > history["entries"][index + 1]["id"]
                for index in range(len(history["entries"]) - 1)
            ),
        )

        scenario.require(
            "dashboard counts match the seat map",
            dashboard["seats"]["occupied"] == summary["occupied"]
            and dashboard["seats"]["confirmed"] == summary["confirmed"]
            and dashboard["seats"]["checked_in"] == summary["checked_in"]
            and dashboard["seats"]["available"] == summary["available"],
        )
        scenario.require(
            "dashboard queue/stack counts match",
            dashboard["waitlist"]["waiting"] == waitlist["count"]
            and dashboard["stack"]["depth"] == stack["depth"],
        )
        scenario.require(
            "ticket issue counter is coherent",
            dashboard["tickets"]["issued_total"] == len(tickets)
            and dashboard["tickets"]["next_ticket_id"] == max((t["ticket_id"] for t in tickets), default=1000) + 1,
            f"issued={dashboard['tickets']['issued_total']} tickets={len(tickets)} "
            f"next={dashboard['tickets']['next_ticket_id']}",
        )

        active_revenue = round(sum(ticket["total_paid"] for ticket in active) + 1e-9, 2)
        refunded = round(sum(ticket["total_paid"] for ticket in cancelled) + 1e-9, 2)
        scenario.require(
            "revenue matches active tickets",
            abs(dashboard["revenue"]["active_revenue"] - active_revenue) < 0.01,
            f"dashboard={dashboard['revenue']['active_revenue']} expected={active_revenue}",
        )
        scenario.require(
            "refunds match cancelled tickets",
            abs(dashboard["revenue"]["refunded_amount"] - refunded) < 0.01,
            f"dashboard={dashboard['revenue']['refunded_amount']} expected={refunded}",
        )

        if direct_db and self.db_path:
            try:
                conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=10)
                conn.row_factory = sqlite3.Row
                try:
                    active_rows = conn.execute(
                        "SELECT seat_no, status FROM tickets WHERE status IN ('confirmed','checked_in')"
                    ).fetchall()
                    db_tickets = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
                    db_wait = conn.execute("SELECT COUNT(*) FROM waitlist WHERE status='waiting'").fetchone()[0]
                    db_stack = conn.execute(
                        "SELECT COUNT(*) FROM cancelled_stack WHERE active=1"
                    ).fetchone()[0]
                    db_history = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
                    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                finally:
                    conn.close()
                scenario.require("SQLite integrity check passes", integrity == "ok", integrity)
                scenario.require("SQLite ticket count matches API", db_tickets == len(tickets))
                scenario.require("SQLite active seat count matches", len(active_rows) == summary["occupied"])
                scenario.require("SQLite has no duplicate active seats", len({row["seat_no"] for row in active_rows}) == len(active_rows))
                scenario.require("SQLite waitlist count matches", db_wait == waitlist["count"])
                scenario.require("SQLite stack count matches", db_stack == stack["depth"])
                scenario.require("SQLite history count matches", db_history == history["total_all"])
            except sqlite3.Error as exc:
                scenario.require("SQLite direct inspection", False, str(exc))

        return {
            "occupied": summary["occupied"],
            "available": summary["available"],
            "checked_in": summary["checked_in"],
            "waitlist": waitlist["count"],
            "stack": stack["depth"],
            "history": history["total_all"],
            "issued": len(tickets),
            "revenue": active_revenue,
            "refunded": refunded,
        }

    def reset(self) -> None:
        assert self.api is not None
        result = self.api.post("/api/admin/reset", {"confirm": "RESET"})
        if result.status != 200:
            raise RuntimeError(f"reset failed: HTTP {result.status} {result.text[:300]}")

    # -- scenarios ---------------------------------------------------------

    def scenario_fuzz(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        requests = []
        malformed_bodies = [b"{", b"not json", b"[]", b'{"name": NaN}', b'"text"']
        for raw in malformed_bodies:
            requests.append(api.request("POST", "/api/tickets", raw_body=raw))
        requests.append(api.request("POST", "/api/tickets", raw_body=b""))
        requests.append(api.request("GET", "/api/tickets?limit=9999"))
        requests.append(api.request("GET", "/api/tickets?offset=-2"))
        requests.append(api.request("GET", "/api/tickets?status=bogus"))
        requests.append(api.request("GET", "/api/history?action=BOGUS"))
        requests.append(api.request("GET", "/api/this-does-not-exist"))
        requests.append(api.request("PUT", "/api/tickets"))
        requests.append(api.request("PATCH", "/api/tickets/1001/cancel"))
        requests.append(api.request("DELETE", "/api/tickets"))
        requests.append(api.request("POST", "/api/nope", {}))
        requests.append(api.request("GET", "/static/%2e%2e/app.py"))
        requests.append(api.request("GET", "/static/../ticket_core.py"))

        invalid_payloads = [
            {},
            {"name": "A", "age": 30, "email": "a@example.com"},
            {"name": "x" * 61, "age": 30, "email": "a@example.com"},
            {"name": "Fuzz", "age": -1, "email": "a@example.com"},
            {"name": "Fuzz", "age": 121, "email": "a@example.com"},
            {"name": "Fuzz", "age": "31", "email": "a@example.com"},
            {"name": "Fuzz", "age": True, "email": "a@example.com"},
            {"name": "Fuzz", "age": 30, "email": "not-email"},
            {"name": "Fuzz", "age": 30, "email": "a@example.com", "phone": "123"},
            {"name": "Fuzz", "age": 30, "email": "a@example.com", "promo_code": "FREEFUZZ"},
            {"name": "Fuzz", "age": 30, "email": "a@example.com", "seat_no": 0},
            {"name": "Fuzz", "age": 30, "email": "a@example.com", "seat_no": 21},
            {"name": "Fuzz", "age": 30, "email": "a@example.com", "seat_no": "1"},
            {"name": "=HYPERLINK(1)", "age": 999, "email": "a@example.com"},
            {"name": "x' OR '1'='1", "age": 999, "email": "sqli@example.com"},
            {"name": "Fuzz", "age": 30, "email": "' OR 1=1 --"},
            {"name": "Fuzz", "age": 999, "email": "a@example.com", "seat_no": 1, "junk": {"nested": "value"}},
        ]
        for payload in invalid_payloads:
            requests.append(api.post("/api/tickets", payload))

        for query in (
            "x' OR 1=1 --",
            "'; DROP TABLE tickets; --",
            "%",
            "_",
            "A1",
            "1001",
            "<script>alert(1)</script>",
        ):
            requests.append(api.get("/api/tickets?q=" + quote(query)))
            requests.append(api.get("/api/history?q=" + quote(query)))

        sc.record_many(requests)
        sc.require("no 5xx from fuzzing", sc.server_errors == 0)
        sc.require("no transport failures from fuzzing", sc.transport_errors == 0)
        acceptable = {0, 200, 201, 400, 404, 405, 413, 422}
        bad = [r for r in requests if r.status not in acceptable]
        sc.require("fuzzing gets deliberate HTTP statuses", not bad, ", ".join(str(r.status) for r in bad[:10]))

        # Valid bookings must still work after hostile input.
        valid = api.post(
            "/api/tickets",
            person_payload("Fuzz Survivor", "survivor@stress.test", seat_no=2),
        )
        sc.record(valid)
        sc.require("valid booking still succeeds after fuzzing", valid.status == 201)
        sc.require("SQL injection did not corrupt the schema", valid.status == 201 and valid.json["ticket"]["seat_no"] == 2)
        seats = api.get("/api/seats")
        sc.record(seats)
        sc.require("exactly one seat sold during fuzzing", seats.json["summary"]["occupied"] == 1)
        # Reset for the clean booking rush.
        self.reset()

    def scenario_booking_rush(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        total = self.args.booking_requests
        seat_one_requests = total // 2
        auto_requests = total - seat_one_requests

        def attempt(index: int) -> Result:
            if index < seat_one_requests:
                payload = person_payload(f"Seat Racer {index}", f"racer{index}@stress.test", seat_no=1)
            else:
                payload = person_payload(f"Auto Racer {index}", f"auto{index}@stress.test")
            return api.post("/api/tickets", payload)

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=self.args.workers) as pool:
            results = list(pool.map(attempt, range(total)))
        duration = time.perf_counter() - started
        sc.record_many(results)
        successes = [r for r in results if r.status == 201]
        sc.require("exactly 20 bookings succeed", len(successes) == 20, f"got {len(successes)}")
        sc.require("no 5xx under booking contention", sc.server_errors == 0)
        sc.require("no transport failures", sc.transport_errors == 0)
        sc.require(
            "every rejected booking is a clean 409",
            all(r.status == 409 for r in results if r.status != 201),
            ", ".join(sorted({str(r.status) for r in results if r.status != 201})),
        )
        sc.require(
            "exactly one specific-seat booking wins",
            sum(1 for r in successes if r.json["ticket"]["seat_no"] == 1) == 1,
        )
        codes = Counter(r.error_code() for r in results if r.status != 201)
        sc.require(
            "rejection codes are SEAT_TAKEN or SOLD_OUT",
            set(codes) <= {"SEAT_TAKEN", "SOLD_OUT"},
            str(dict(codes)),
        )

        seats_result = api.get("/api/seats")
        tickets_result = api.get("/api/tickets?limit=500")
        dashboard_result = api.get("/api/dashboard")
        sc.record(seats_result)
        sc.record(tickets_result)
        sc.record(dashboard_result)
        seats = seats_result.json
        tickets = tickets_result.json["tickets"]
        dashboard = dashboard_result.json
        sc.require("all 20 seats are now occupied", seats["summary"]["occupied"] == 20)
        sc.require("no seats remain", seats["summary"]["available"] == 0)
        sc.require("booked seats are exactly 1..20", sorted(t["seat_no"] for t in tickets) == list(range(1, 21)))
        sc.require("no duplicate seats in the database", len({t["seat_no"] for t in tickets}) == 20)
        sc.require("ticket ids are unique", len({t["ticket_id"] for t in tickets}) == 20)
        sc.require("next ticket id advanced to 1021", dashboard["tickets"]["next_ticket_id"] == 1021)
        sc.require("revenue equals 20 active tickets", dashboard["revenue"]["active_revenue"] > 0)
        expected_revenue = round(sum(t["total_paid"] for t in tickets), 2)
        sc.require(
            "dashboard revenue matches booked tickets",
            abs(dashboard["revenue"]["active_revenue"] - expected_revenue) < 0.01,
            f"{dashboard['revenue']['active_revenue']} vs {expected_revenue}",
        )
        sc.require(
            "tier counts are 5 VIP / 5 Premium / 10 Standard",
            [dashboard["revenue"]["by_tier"][tier]["tickets"] for tier in ("VIP", "Premium", "Standard")]
            == [5, 5, 10],
        )
        sc.require("booking latency p99 under 1s", percentile(sc.latencies, 0.99) < 1.0)
        sc.notes.append(
            f"{seat_one_requests} requests fought over seat A1, {auto_requests} requested auto-assignment; "
            f"20 winners, {len(results) - 20} clean 409s; burst took {duration:.2f}s."
        )

    def scenario_waitlist_rush(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        unique = 50
        duplicates = 20
        emails = [f"queued{i}@stress.test" for i in range(unique)]
        duplicate_emails = [f"QUEUED{i}@Stress.Test" for i in range(5)] * 4
        tasks = []
        for email in emails:
            tasks.append(person_payload(email.split("@")[0], email))
        for email in duplicate_emails:
            tasks.append(person_payload("Duplicate", email))
        random.Random(11).shuffle(tasks)

        def attempt(index: int) -> Result:
            return api.post("/api/waitlist", tasks[index])

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=self.args.workers) as pool:
            results = list(pool.map(attempt, range(len(tasks))))
        duration = time.perf_counter() - started
        sc.record_many(results)
        sc.require("exactly 15 waitlist joins succeed", sum(1 for r in results if r.status == 201) == 15)
        sc.require("no 5xx during waitlist rush", sc.server_errors == 0)
        sc.require("no transport failures", sc.transport_errors == 0)
        failure_codes = Counter(r.error_code() for r in results if r.status != 201)
        sc.require(
            "rejections are capacity or duplicate errors",
            set(failure_codes) <= {"WAITLIST_FULL", "ALREADY_WAITLISTED"},
            str(dict(failure_codes)),
        )
        waitlist = api.get("/api/waitlist")
        sc.record(waitlist)
        sc.require("waitlist is exactly full", waitlist.json["count"] == 15)
        sc.require(
            "waitlist emails are unique",
            len({entry["email"] for entry in waitlist.json["entries"]}) == 15,
        )
        sc.require(
            "queue positions are FIFO 1..15",
            [entry["position"] for entry in waitlist.json["entries"]] == list(range(1, 16)),
        )
        sc.require(
            "queue ids are strictly increasing",
            all(
                waitlist.json["entries"][index]["id"] < waitlist.json["entries"][index + 1]["id"]
                for index in range(14)
            ),
        )
        sc.notes.append(
            f"{unique} unique + {len(tasks) - unique} duplicate join attempts in {duration:.2f}s; "
            f"capacity held at 15, rejections: {dict(failure_codes)}."
        )

        # Drain the queue for the history-saturation scenario.
        drain_results = []
        for entry in waitlist.json["entries"]:
            drain_results.append(api.delete(f"/api/waitlist/{entry['id']}"))
        sc.record_many(drain_results)
        sc.require("all waitlist entries can leave", all(r.status == 200 for r in drain_results))
        sc.require("waitlist is empty after draining", api.get("/api/waitlist").json["count"] == 0)

    def scenario_history_saturation(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        current = api.get("/api/history?limit=1").json["total_all"]
        cycles = max(1, (500 - current) // 2 + 8)
        results = []
        for index in range(cycles):
            joined = api.post(
                "/api/waitlist",
                person_payload("History Cyclist", "history.cyclist@stress.test"),
            )
            results.append(joined)
            if joined.status == 201:
                entry_id = joined.json["entry"]["id"]
                results.append(api.delete(f"/api/waitlist/{entry_id}"))
            else:
                break
        sc.record_many(results)
        sc.require("history cycling operations all succeed", all(r.status in (200, 201) for r in results))
        history = api.get("/api/history?limit=500")
        sc.record(history)
        sc.require("history is capped at 500", history.json["total_all"] == 500)
        sc.require("history response returns 500 rows", len(history.json["entries"]) == 500)
        sc.require("newest history row is retained", history.json["entries"][0]["action"] == "LEFT_WAITLIST")
        sc.require(
            "oldest history row was trimmed",
            history.json["entries"][-1]["id"] > 1,
            f"oldest id={history.json['entries'][-1]['id']}",
        )
        sc.require("waitlist is empty again", api.get("/api/waitlist").json["count"] == 0)
        sc.notes.append(
            f"Started at {current} records, ran {len(results)} operations to force trimming; "
            f"history stayed at exactly 500."
        )

    def scenario_churn(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None

        # Deterministic prelude so every operation family is exercised before
        # the nondeterministic storm.
        prelude_ops: list[tuple[str, Result]] = []
        op_success: Counter[str] = Counter()

        def do(action: str, result: Result) -> Result:
            prelude_ops.append((action, result))
            if result.status in (200, 201):
                op_success[action] += 1
            return result

        def confirmed_tickets() -> list:
            return api.get("/api/tickets?status=confirmed&limit=500").json["tickets"]

        for index in range(4):
            do(
                "join",
                api.post(
                    "/api/waitlist",
                    person_payload(f"Churn Waiter {index}", f"churn.wait{index}@stress.test"),
                ),
            )
        for ticket in confirmed_tickets()[:2]:
            do("cancel", api.post(f"/api/tickets/{ticket['ticket_id']}/cancel"))
        remaining_waiters = api.get("/api/waitlist").json["entries"]
        sc.require("prelude leaves waiting entries to exercise leave", len(remaining_waiters) >= 1)
        do("leave", api.delete(f"/api/waitlist/{remaining_waiters[0]['id']}"))
        for ticket in confirmed_tickets()[:2]:
            do("checkin", api.post(f"/api/tickets/{ticket['ticket_id']}/checkin"))
        # No waiters should remain after this promotion fills the freed seat.
        for _ in range(2):
            for ticket in confirmed_tickets()[:1]:
                do("cancel", api.post(f"/api/tickets/{ticket['ticket_id']}/cancel"))
        seats_now = api.get("/api/seats").json["seats"]
        free_seat = next((seat for seat in seats_now if seat["status"] == "available"), None)
        sc.require("prelude finds a free seat after draining waitlist", free_seat is not None)
        booked = do(
            "book",
            api.post(
                "/api/tickets",
                person_payload("Churn Prelude Guest", "churn.prelude@stress.test", seat_no=free_seat["seat_no"]),
            ),
        )
        if booked.status == 201:
            do("cancel", api.post(f"/api/tickets/{booked.json['ticket']['ticket_id']}/cancel"))
        stack_now = api.get("/api/stack").json["entries"]
        if stack_now:
            do("restore", api.post(f"/api/tickets/{stack_now[0]['ticket_id']}/restore"))

        sc.record_many([result for _, result in prelude_ops])
        sc.require(
            "churn prelude operations succeed",
            all(result.status in (200, 201) for _, result in prelude_ops),
            ", ".join(f"{action}:{result.status}:{result.error_code()}" for action, result in prelude_ops if result.status not in (200, 201)),
        )
        for action in ("join", "cancel", "leave", "checkin", "book", "restore"):
            sc.require(f"churn prelude exercised {action}", op_success[action] > 0)

        per_worker = self.args.churn_iterations
        results: list[Result] = []
        read_errors = 0
        op_counts: Counter[str] = Counter()
        lock = threading.Lock()

        def worker(worker_id: int) -> None:
            nonlocal read_errors
            local_rng = random.Random(9000 + worker_id)
            local_results: list[Result] = []
            local_ops: Counter[str] = Counter()
            local_success: Counter[str] = Counter()
            local_read_errors = 0
            for _ in range(per_worker):
                try:
                    active_resp = api.get("/api/tickets?status=active&limit=500")
                    stack_resp = api.get("/api/stack")
                    waiting_resp = api.get("/api/waitlist")
                    seats_resp = api.get("/api/seats")
                except Exception:
                    local_read_errors += 1
                    continue
                for resp in (active_resp, stack_resp, waiting_resp, seats_resp):
                    if resp.status == 0:
                        local_read_errors += 1
                if min(active_resp.status, stack_resp.status, waiting_resp.status, seats_resp.status) >= 500:
                    local_read_errors += 1
                    continue
                active_tickets = active_resp.json["tickets"] if active_resp.json else []
                stack_entries = stack_resp.json["entries"] if stack_resp.json else []
                waiting_entries = waiting_resp.json["entries"] if waiting_resp.json else []
                seat_rows = seats_resp.json["seats"] if seats_resp.json else []
                action = local_rng.choices(
                    ["cancel", "restore", "checkin", "book", "join", "leave"],
                    weights=[24, 14, 16, 20, 13, 13],
                )[0]
                local_ops[action] += 1
                if action == "cancel":
                    candidates = [t for t in active_tickets if t["status"] == "confirmed"]
                    if not candidates:
                        continue
                    target = local_rng.choice(candidates)
                    result = api.post(f"/api/tickets/{target['ticket_id']}/cancel")
                elif action == "restore":
                    if not stack_entries:
                        continue
                    target = local_rng.choice(stack_entries)
                    result = api.post(f"/api/tickets/{target['ticket_id']}/restore")
                elif action == "checkin":
                    candidates = [t for t in active_tickets if t["status"] == "confirmed"]
                    if not candidates:
                        continue
                    target = local_rng.choice(candidates)
                    result = api.post(f"/api/tickets/{target['ticket_id']}/checkin")
                elif action == "book":
                    available = [s["seat_no"] for s in seat_rows if s["status"] == "available"]
                    seat_no = local_rng.choice(available) if available and local_rng.random() < 0.75 else None
                    result = api.post(
                        "/api/tickets",
                        person_payload(
                            f"Churn Guest {worker_id}-{local_ops[action]}",
                            f"churn.{worker_id}.{local_ops[action]}.{time.time_ns()}@stress.test",
                            seat_no=seat_no,
                        ),
                    )
                elif action == "join":
                    result = api.post(
                        "/api/waitlist",
                        person_payload(
                            f"Churn Queue {worker_id}-{local_ops[action]}",
                            f"churn.queue.{worker_id}.{local_ops[action]}.{time.time_ns()}@stress.test",
                        ),
                    )
                else:
                    if not waiting_entries:
                        continue
                    target = local_rng.choice(waiting_entries)
                    result = api.delete(f"/api/waitlist/{target['id']}")
                local_results.append(result)
                if result.status in (200, 201):
                    local_success[action] += 1
            with lock:
                results.extend(local_results)
                op_counts.update(local_ops)
                op_success.update(local_success)
                read_errors += local_read_errors

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=self.args.churn_workers) as pool:
            list(pool.map(worker, range(self.args.churn_workers)))
        duration = time.perf_counter() - started
        sc.record_many(results)
        sc.require("no write request returned 5xx", all(r.status < 500 for r in results),
                   str(Counter(r.status for r in results)))
        sc.require("no transport errors under churn", all(not r.error for r in results))
        sc.require("no read errors under churn", read_errors == 0, str(read_errors))
        allowed_codes = {
            "SEAT_TAKEN", "SOLD_OUT", "ALREADY_CANCELLED", "ALREADY_CHECKED_IN",
            "TICKET_CANCELLED", "STACK_FULL", "NO_SEATS", "NOT_CANCELLED",
            "NOT_IN_STACK", "WAITLIST_FULL", "ALREADY_WAITLISTED", "NOT_WAITING",
            "WAITLIST_NOT_FOUND", "TICKET_NOT_FOUND",
        }
        unexpected = {code for code in sc.error_codes if code not in allowed_codes}
        sc.require("all domain errors are expected", not unexpected, str(unexpected))
        sc.require("all operation families succeed at least once", all(op_success[a] > 0 for a in ("cancel", "restore", "checkin", "book", "join", "leave")),
                   str(dict(op_success)))
        sc.notes.append(
            f"{self.args.churn_workers} workers × {per_worker} iterations in {duration:.2f}s. "
            f"writes: {dict(op_counts)}, successes: {dict(op_success)}, reads: {read_errors} errors."
        )
        # Churn's own integrity assertions.
        self.check_invariants(sc)

    def scenario_sse(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        parsed = urlsplit(self.base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        clients = [SSEClient(host, port) for _ in range(5)]
        for client in clients:
            client.start()
        try:
            deadline = time.time() + 8
            while time.time() < deadline and not all(client.ready.is_set() for client in clients):
                time.sleep(0.05)
            sc.require("all SSE clients complete their handshake", all(client.ready.is_set() for client in clients),
                       ", ".join(client.error or "timeout" for client in clients if not client.ready.is_set()))

            # Try a sequence of state-changing actions until one succeeds; a
            # failed attempt (e.g. restore with no free seat) does not broadcast.
            stack = api.get("/api/stack").json["entries"]
            confirmed = api.get("/api/tickets?status=confirmed&limit=500").json["tickets"]
            waitlist = api.get("/api/waitlist").json["entries"]
            seats = api.get("/api/seats").json["seats"]
            trigger_actions = []
            if stack:
                trigger_actions.append(lambda: api.post(f"/api/tickets/{stack[0]['ticket_id']}/restore"))
            if confirmed:
                trigger_actions.append(lambda: api.post(f"/api/tickets/{confirmed[0]['ticket_id']}/cancel"))
            if waitlist:
                trigger_actions.append(lambda: api.delete(f"/api/waitlist/{waitlist[0]['id']}"))
            free_seat = next((seat for seat in seats if seat["status"] == "available"), None)
            if free_seat:
                trigger_actions.append(
                    lambda: api.post(
                        "/api/tickets",
                        person_payload("SSE Guest", "sse.guest@stress.test", seat_no=free_seat["seat_no"]),
                    )
                )
            trigger = None
            for action in trigger_actions:
                result = action()
                sc.record(result)
                if result.status in (200, 201):
                    trigger = result
                    break
            if trigger is None:
                trigger = api.post("/api/waitlist", person_payload("SSE Guest", "sse.guest@stress.test"))
                sc.record(trigger)
            sc.require("an update-triggering action succeeds", trigger is not None and trigger.status in (200, 201),
                       f"HTTP {trigger.status} {trigger.error_code()}")
            received = 0
            for client in clients:
                if client.wait_for_update(timeout=8):
                    received += 1
            sc.require("every SSE client receives the update", received == len(clients), f"{received}/{len(clients)}")
            for index, client in enumerate(clients):
                sc.require(f"SSE client {index + 1} received valid JSON", any('"action"' in event for event in client.updates))
            sc.notes.append(f"5 persistent EventSource clients received the update within one broadcast.")
        finally:
            for client in clients:
                client.stop()
            for client in clients:
                client.join(timeout=3)

    def scenario_load(self, sc: Scenario) -> None:
        api = self.api
        assert api is not None
        total = self.args.requests
        workers = self.args.workers
        paths = [
            ("/api/seats", 30),
            ("/api/dashboard", 20),
            ("/api/tickets?limit=50", 20),
            ("/api/history?limit=100", 15),
            ("/api/waitlist", 5),
            ("/api/stack", 5),
            ("/api/event", 5),
        ]
        weighted_paths = [path for path, weight in paths for _ in range(weight)]
        results: list[Result] = []
        lock = threading.Lock()

        def worker(worker_id: int) -> None:
            rng = random.Random(5000 + worker_id)
            count = total // workers + (1 if worker_id < total % workers else 0)
            local: list[Result] = []
            conn = api.connection()
            for _ in range(count):
                path = rng.choice(weighted_paths)
                started = time.perf_counter()
                try:
                    conn.request("GET", path, headers={"Accept": "application/json"})
                    response = conn.getresponse()
                    response.read()
                    elapsed = time.perf_counter() - started
                    local.append(Result(response.status, None, "", None, elapsed))
                except Exception as exc:  # noqa: BLE001
                    local.append(Result(0, None, "", f"{type(exc).__name__}: {exc}", time.perf_counter() - started))
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = api.connection()
            try:
                conn.close()
            except Exception:
                pass
            with lock:
                results.extend(local)

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(worker, range(workers)))
        duration = time.perf_counter() - started
        sc.record_many(results)
        sc.require("all load-test requests return 200", all(r.status == 200 for r in results),
                   str(Counter(r.status for r in results)))
        sc.require("no transport errors during load", all(not r.error for r in results))
        sc.require("no 5xx during load", sc.server_errors == 0)
        stats = latency_stats([result.elapsed for result in results])
        sc.notes.append(
            f"{total} read requests across {workers} keep-alive workers in {duration:.2f}s — "
            f"{total / duration:.0f} req/s; latency p50 {fmt_ms(stats['p50'])}, "
            f"p95 {fmt_ms(stats['p95'])}, p99 {fmt_ms(stats['p99'])}, max {fmt_ms(stats['max'])}."
        )
        sc.require("throughput is useful (>100 req/s)", total / duration > 100, f"{total / duration:.0f} req/s")
        sc.require("p95 read latency under 500ms", stats["p95"] < 0.5, fmt_ms(stats["p95"]))
        self.load_stats = stats
        self.load_throughput = total / duration

    def scenario_integrity(self, sc: Scenario) -> None:
        self.final_state = self.check_invariants(sc)

    # -- report ------------------------------------------------------------

    def render_report(self) -> str:
        lines: list[str] = []
        lines.append("# Bookmark'd — Stress Test Report")
        lines.append("")
        lines.append(f"Generated: {utc_timestamp()}")
        lines.append("")
        lines.append("## Environment")
        lines.append("")
        lines.append("| Item | Value |")
        lines.append("|---|---|")
        for key, value in self.env_info.items():
            lines.append(f"| {key.replace('_', ' ').title()} | `{value}` |")
        lines.append(f"| Total test time | {time.perf_counter() - self.started_at:.2f}s |")
        lines.append("| Harness | `tests/stress_test.py` |")
        lines.append("")
        lines.append("## Summary")
        lines.append("")
        lines.append("| # | Scenario | Requests | Duration | 2xx | 4xx | 5xx | Transport errors | Result |")
        lines.append("|---:|---|---:|---:|---:|---:|---:|---:|---|")
        for index, scenario in enumerate(self.scenarios, start=1):
            two_xx = sum(count for status, count in scenario.statuses.items() if status.startswith("2"))
            four_xx = sum(count for status, count in scenario.statuses.items() if status.startswith("4"))
            five_xx = sum(count for status, count in scenario.statuses.items() if status.startswith("5"))
            lines.append(
                f"| {index} | {scenario.title} | {scenario.requests} | {scenario.duration:.2f}s | "
                f"{two_xx} | {four_xx} | {five_xx} | {scenario.transport_errors} | "
                f"{'PASS' if scenario.passed else 'FAIL'} |"
            )
        lines.append("")
        all_passed = all(scenario.passed for scenario in self.scenarios)
        lines.append(f"**Overall: {'PASS — all checks passed.' if all_passed else 'FAIL — see scenario details.'}**")
        lines.append("")
        lines.append("## Scenario details")
        lines.append("")
        for index, scenario in enumerate(self.scenarios, start=1):
            lines.append(f"### {index}. {scenario.title} — {'PASS' if scenario.passed else 'FAIL'}")
            lines.append("")
            if scenario.description:
                lines.append(scenario.description)
                lines.append("")
            lines.append(
                f"- Requests: **{scenario.requests}** in **{scenario.duration:.2f}s**"
                f" ({scenario.requests / scenario.duration if scenario.duration else 0:.1f} req/s)"
            )
            lines.append(f"- Status distribution: `{dict(sorted(scenario.statuses.items()))}`")
            if scenario.error_codes:
                lines.append(f"- Expected domain errors: `{dict(scenario.error_codes)}`")
            if scenario.latencies:
                stats = latency_stats(scenario.latencies)
                lines.append(
                    "- Latency: "
                    + " · ".join(f"{key} {fmt_ms(value)}" for key, value in stats.items())
                )
            for check in scenario.checks:
                mark = "✓" if check["ok"] else "✗"
                lines.append(f"- {mark} {check['label']}" + (f" — {check['detail']}" if check["detail"] else ""))
            if scenario.fatal:
                lines.append(f"- ✗ Fatal error: `{scenario.fatal}`")
            for note in scenario.notes:
                lines.append(f"- Note: {note}")
            lines.append("")
        if hasattr(self, "load_stats"):
            stats = self.load_stats
            lines.append("## Load test latency")
            lines.append("")
            lines.append("| Metric | Value |")
            lines.append("|---|---|")
            for key, value in stats.items():
                lines.append(f"| {key.upper()} | {fmt_ms(value)} |")
            lines.append(f"| Throughput | {getattr(self, 'load_throughput', 0):.0f} req/s |")
            lines.append("")
        lines.append("## Final state snapshot")
        lines.append("")
        if hasattr(self, "final_state"):
            lines.append("| Metric | Value |")
            lines.append("|---|---|")
            for key, value in self.final_state.items():
                if isinstance(value, float):
                    value = f"${value:,.2f}"
                lines.append(f"| {key.replace('_', ' ').title()} | {value} |")
            lines.append("")
        lines.append("## Notes")
        lines.append("")
        lines.append(
            "- The server serialises mutations with a re-entrant lock around SQLite transactions; "
            "a partial unique index `idx_tickets_active_seat` is the final guard against double-booking."
        )
        lines.append(
            "- The history table is trimmed to the newest 500 rows inside the same write transaction "
            "that creates the new record."
        )
        lines.append(
            "- Waitlist joins are capacity-checked and email-unique while waiting; promotions are FIFO "
            "and happen inside the cancellation transaction."
        )
        lines.append(
            "- Restores prefer the original seat, then a free seat in the same tier, then any free seat; "
            "the original price is honoured."
        )
        lines.append(
            "- These tests use simulated payments; no real payment provider or email delivery is involved."
        )
        lines.append("")
        return "\n".join(lines)

    def run(self) -> int:
        print("=" * 78)
        print("  Bookmark'd — stress & load test")
        print("=" * 78)
        try:
            self.start_server()
            print(f"  Server : {self.env_info['server']}")
            print(f"  Python : {self.env_info['python']} · CPUs: {self.env_info['cpu_count']}")
            self.reset()
            self.run_scenario(
                "fuzz", "API fuzzing & validation",
                "Malformed JSON, hostile strings, invalid payloads, forbidden methods, traversal attempts "
                "and oversized bodies must never produce a 5xx or corrupt data.",
                self.scenario_fuzz,
            )
            self.run_scenario(
                "booking_rush", "Concurrent booking rush",
                f"{self.args.booking_requests} simultaneous bookings compete for 20 seats "
                "(half explicitly fight for seat A1); a seat must never be sold twice.",
                self.scenario_booking_rush,
            )
            self.run_scenario(
                "waitlist_rush", "Waitlist capacity & duplicate race",
                "70 concurrent joins (50 unique + 20 duplicate variants) against a full house; "
                "the FIFO queue must stop at exactly 15 unique waiting entries.",
                self.scenario_waitlist_rush,
            )
            self.run_scenario(
                "history_saturation", "History saturation",
                "Join/leave cycles push the audit log past its 500-row cap; the oldest records are "
                "trimmed while the newest records remain queryable.",
                self.scenario_history_saturation,
            )
            self.run_scenario(
                "churn", "Concurrent churn storm",
                f"{self.args.churn_workers} workers × {self.args.churn_iterations} iterations of cancellations, "
                "restores, check-ins, bookings and waitlist changes, followed by full invariant checks.",
                self.scenario_churn,
            )
            self.run_scenario(
                "sse", "Real-time SSE fan-out",
                "Five EventSource-style subscribers wait for a live mutation; every subscriber must "
                "receive the broadcast.",
                self.scenario_sse,
            )
            self.run_scenario(
                "load", "Read load test",
                f"{self.args.requests} mixed read requests over {self.args.workers} keep-alive connections; "
                "reports throughput and p50/p95/p99 latency.",
                self.scenario_load,
            )
            self.run_scenario(
                "integrity", "Final integrity invariants",
                "A final independent audit of seats, tickets, waitlist, restore stack, history, "
                "revenue and the SQLite file.",
                self.scenario_integrity,
            )
        finally:
            self.stop_server()

        report = self.render_report()
        if self.args.report:
            report_path = Path(self.args.report)
            report_path.write_text(report, encoding="utf-8")
            print(f"\nReport written to {report_path}")

        print("\n" + "=" * 78)
        all_passed = all(scenario.passed for scenario in self.scenarios)
        for scenario in self.scenarios:
            print(f"  {'PASS' if scenario.passed else 'FAIL'}  {scenario.title}")
        print("=" * 78)
        print("  Overall: " + ("PASS — all scenarios green." if all_passed else "FAIL — see details above."))
        print("=" * 78)
        return 0 if all_passed else 1


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bookmark'd concurrency, integrity and load stress test")
    parser.add_argument("--base-url", default=None, help="Test an already running server instead of spawning one")
    parser.add_argument("--no-reset", action="store_true", help="Do not reset server data before running")
    parser.add_argument("--requests", type=int, default=3000, help="Read load test request count (default 3000)")
    parser.add_argument("--workers", type=int, default=32, help="Concurrency for rush/load tests (default 32)")
    parser.add_argument("--booking-requests", type=int, default=160, help="Concurrent booking attempts (default 160)")
    parser.add_argument("--churn-workers", type=int, default=8, help="Concurrent churn workers (default 8)")
    parser.add_argument("--churn-iterations", type=int, default=30, help="Iterations per churn worker (default 30)")
    parser.add_argument("--report", default=str(ROOT / "STRESS_TEST_REPORT.md"),
                        help="Markdown report output path (default STRESS_TEST_REPORT.md)")
    args = parser.parse_args(argv)
    if args.requests < 100:
        parser.error("--requests must be at least 100")
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.booking_requests < 40:
        parser.error("--booking-requests must be at least 40")
    if args.churn_workers < 1 or args.churn_iterations < 1:
        parser.error("churn counts must be positive")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    harness = StressHarness(args)
    try:
        if args.no_reset:
            harness.reset = lambda: None  # type: ignore[method-assign]
        return harness.run()
    except KeyboardInterrupt:
        print("\nInterrupted.")
        harness.stop_server()
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"\nHarness failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc()
        harness.stop_server()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
