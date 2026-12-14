"""HTTP integration tests for the Bookmark'd web app.

Run with:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import Broadcaster, TicketHandler, create_server  # noqa: E402
from ticket_core import TicketEngine  # noqa: E402


class Response:
    def __init__(self, status: int, headers: dict[str, str], raw: bytes) -> None:
        self.status = status
        self.headers = headers
        self.raw = raw
        try:
            self.json = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.json = None

    @property
    def text(self) -> str:
        return self.raw.decode("utf-8", errors="replace")


class APITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tempdir.name, "api-test.db")
        self.engine = TicketEngine(self.db_path)
        self.broadcaster = Broadcaster()
        self.server = create_server(self.engine, self.broadcaster, port=0, quiet=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.broadcaster.close()
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self.tempdir.cleanup()

    # ------------------------------------------------------------------ helpers

    def request(
        self,
        method: str,
        path: str,
        body=None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 5.0,
    ) -> Response:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        request_headers = dict(headers or {})
        data = None
        if raw_body is not None:
            data = raw_body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=request_headers)
            response = conn.getresponse()
            raw = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            return Response(response.status, response_headers, raw)
        finally:
            conn.close()

    def raw_request(self, request_bytes: bytes, timeout: float = 5.0) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as sock:
            sock.sendall(request_bytes)
            sock.settimeout(timeout)
            chunks = []
            while True:
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    break
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)

    def book(self, name: str = "Ada Lovelace", *, seat_no=None, email=None, promo_code=None, age=30):
        payload = {
            "name": name,
            "age": age,
            "email": email or f"{name.lower().replace(' ', '.')}@example.com",
            "phone": "+1 555 010 2030",
        }
        if seat_no is not None:
            payload["seat_no"] = seat_no
        if promo_code:
            payload["promo_code"] = promo_code
        return self.request("POST", "/api/tickets", payload)

    def error_code(self, response: Response) -> str:
        self.assertIsNotNone(response.json, response.text)
        self.assertIn("error", response.json)
        return response.json["error"].get("code")

    # -------------------------------------------------------------------- basics

    def test_health_event_and_static_assets(self) -> None:
        health = self.request("GET", "/api/health")
        self.assertEqual(health.status, 200)
        self.assertEqual(health.json["status"], "ok")
        self.assertEqual(health.json["service"], "bookmarkd")
        self.assertGreaterEqual(health.json["revision"], 0)

        event = self.request("GET", "/api/event")
        self.assertEqual(event.status, 200)
        self.assertEqual(event.json["limits"]["seats"], 20)
        self.assertEqual(event.json["limits"]["waitlist"], 15)
        self.assertEqual(event.json["limits"]["history"], 500)
        self.assertEqual(event.json["limits"]["stack"], 20)
        self.assertEqual(len(event.json["tiers"]), 3)
        self.assertEqual(len(event.json["promos"]), 2)

        index = self.request("GET", "/")
        self.assertEqual(index.status, 200)
        self.assertIn("text/html", index.headers["content-type"])
        self.assertIn("Bookmark'd", index.text)
        self.assertIn("frame-ancestors", index.headers.get("content-security-policy", ""))
        self.assertEqual(index.headers["x-content-type-options"], "nosniff")
        self.assertEqual(index.headers["x-frame-options"], "DENY")

        css = self.request("GET", "/static/css/styles.css")
        self.assertEqual(css.status, 200)
        self.assertIn("text/css", css.headers["content-type"])
        self.assertIn("Bookmark'd", css.headers.get("cache-control", "") + css.text)

        js = self.request("GET", "/static/js/app.js")
        self.assertEqual(js.status, 200)
        self.assertIn("javascript", js.headers["content-type"])

        font = self.request("GET", "/static/fonts/inter-var.woff2")
        self.assertEqual(font.status, 200)
        self.assertEqual(font.headers["content-type"], "font/woff2")
        self.assertIn("max-age", font.headers["cache-control"])

        favicon = self.request("GET", "/favicon.ico")
        self.assertEqual(favicon.status, 200)
        self.assertIn("svg", favicon.headers["content-type"])

    def test_health_liveness_endpoint(self) -> None:
        response = self.request("GET", "/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.json, {"status": "ok"})
        self.assertEqual(response.text, '{"status":"ok"}')
        self.assertIn("application/json", response.headers["content-type"])

        with_query = self.request("GET", "/health?probe=1")
        self.assertEqual(with_query.status, 200)
        self.assertEqual(with_query.json, {"status": "ok"})

        post = self.request("POST", "/health")
        self.assertEqual(post.status, 405)
        self.assertEqual(self.error_code(post), "METHOD_NOT_ALLOWED")
        self.assertEqual(post.headers.get("allow"), "GET")

    def test_seats_and_initial_dashboard(self) -> None:
        seats = self.request("GET", "/api/seats")
        self.assertEqual(seats.status, 200)
        self.assertEqual(len(seats.json["seats"]), 20)
        self.assertEqual(seats.json["summary"]["available"], 20)
        self.assertEqual(seats.json["seats"][0]["seat_label"], "A1")
        self.assertEqual(seats.json["seats"][0]["tier"], "VIP")

        dashboard = self.request("GET", "/api/dashboard")
        self.assertEqual(dashboard.status, 200)
        self.assertEqual(dashboard.json["tickets"]["next_ticket_id"], 1001)
        self.assertEqual(dashboard.json["recent_checkins"], [])

    # ------------------------------------------------------------------- booking

    def test_create_ticket(self) -> None:
        response = self.book("Maya Chen", seat_no=3, promo_code="NEON10")
        self.assertEqual(response.status, 201, response.text)
        ticket = response.json["ticket"]
        self.assertEqual(ticket["ticket_id"], 1001)
        self.assertEqual(ticket["seat_label"], "A3")
        self.assertEqual(ticket["tier"], "VIP")
        self.assertEqual(ticket["discount"], 14.9)
        self.assertEqual(ticket["total_paid"], 137.6)
        self.assertEqual(ticket["email"], "maya.chen@example.com")
        self.assertIn("Booking confirmed", response.json["message"])

        dashboard = self.request("GET", "/api/dashboard")
        self.assertEqual(dashboard.json["seats"]["available"], 19)
        self.assertEqual(dashboard.json["revenue"]["active_revenue"], 137.6)

        detail = self.request("GET", "/api/tickets/1001")
        self.assertEqual(detail.status, 200)
        self.assertEqual(detail.json["ticket"]["name"], "Maya Chen")
        self.assertEqual([entry["action"] for entry in detail.json["history"]], ["BOOKED"])
        self.assertFalse(detail.json["in_stack"])

    def test_invalid_json_and_payload_limits(self) -> None:
        response = self.request("POST", "/api/tickets", raw_body=b"{not json")
        self.assertEqual(response.status, 400)
        self.assertEqual(self.error_code(response), "INVALID_JSON")

        response = self.request("POST", "/api/tickets", raw_body=b"[]")
        self.assertEqual(response.status, 400)
        self.assertEqual(self.error_code(response), "INVALID_JSON")

        response = self.request("POST", "/api/tickets", raw_body=b'{"name": NaN}')
        self.assertEqual(response.status, 400)
        self.assertEqual(self.error_code(response), "INVALID_JSON")

        oversized = (
            b"POST /api/tickets HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\nContent-Length: 70000\r\n\r\n"
        )
        raw = self.raw_request(oversized)
        self.assertIn(b" 413 ", raw.split(b"\r\n", 1)[0] + b" ")
        self.assertIn(b"PAYLOAD_TOO_LARGE", raw)

        chunked = (
            b"POST /api/tickets HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
        )
        raw = self.raw_request(chunked)
        self.assertIn(b" 400 ", raw.split(b"\r\n", 1)[0] + b" ")
        self.assertIn(b"BAD_REQUEST", raw)

    def test_validation_error_shape(self) -> None:
        for payload, field in (
            ({"name": "A", "age": 30, "email": "a@example.com"}, "name"),
            ({"name": "Ada", "age": 999, "email": "a@example.com"}, "age"),
            ({"name": "Ada", "age": 30, "email": "nope"}, "email"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "promo_code": "BAD"}, "promo_code"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "seat_no": 99}, "seat_no"),
        ):
            with self.subTest(field=field):
                response = self.request("POST", "/api/tickets", payload)
                self.assertEqual(response.status, 422)
                expected_code = "INVALID_PROMO" if field == "promo_code" else "VALIDATION_ERROR"
                self.assertEqual(self.error_code(response), expected_code)
                self.assertEqual(response.json["error"]["field"], field)
                self.assertTrue(response.json["error"]["message"])
        self.assertEqual(self.request("GET", "/api/seats").json["summary"]["occupied"], 0)

    def test_booking_conflict_and_sold_out(self) -> None:
        self.assertEqual(self.book("Ada", seat_no=1).status, 201)
        conflict = self.book("Grace", seat_no=1)
        self.assertEqual(conflict.status, 409)
        self.assertEqual(self.error_code(conflict), "SEAT_TAKEN")
        self.assertEqual(conflict.json["error"]["seat_no"], 1)

        for index in range(2, 21):
            response = self.book(f"Passenger {index}", email=f"p{index}@example.com")
            self.assertEqual(response.status, 201, response.text)

        sold_out = self.book("Late")
        self.assertEqual(sold_out.status, 409)
        self.assertEqual(self.error_code(sold_out), "SOLD_OUT")
        self.assertEqual(self.request("GET", "/api/seats").json["summary"]["available"], 0)

    # ------------------------------------------------------------------ waitlist

    def test_waitlist_endpoints(self) -> None:
        join = self.request(
            "POST", "/api/waitlist", {"name": "Nina Patel", "age": 30, "email": "nina@example.com"}
        )
        self.assertEqual(join.status, 201)
        entry = join.json["entry"]
        self.assertEqual(entry["position"], 1)
        self.assertEqual(entry["status"], "waiting")

        duplicate = self.request(
            "POST", "/api/waitlist", {"name": "Nina Again", "age": 30, "email": "NINA@example.com"}
        )
        self.assertEqual(duplicate.status, 409)
        self.assertEqual(self.error_code(duplicate), "ALREADY_WAITLISTED")
        self.assertEqual(duplicate.json["error"]["position"], 1)

        second = self.request(
            "POST", "/api/waitlist", {"name": "Theo Martin", "age": 40, "email": "theo@example.com"}
        )
        self.assertEqual(second.status, 201)

        listing = self.request("GET", "/api/waitlist")
        self.assertEqual(listing.status, 200)
        self.assertEqual(listing.json["count"], 2)
        self.assertEqual([e["position"] for e in listing.json["entries"]], [1, 2])

        leave = self.request("DELETE", f"/api/waitlist/{entry['id']}")
        self.assertEqual(leave.status, 200)
        self.assertEqual(leave.json["entry"]["status"], "left")
        listing = self.request("GET", "/api/waitlist")
        self.assertEqual(listing.json["count"], 1)
        self.assertEqual(listing.json["entries"][0]["name"], "Theo Martin")
        self.assertEqual(listing.json["entries"][0]["position"], 1)

        again = self.request("DELETE", f"/api/waitlist/{entry['id']}")
        self.assertEqual(again.status, 409)
        self.assertEqual(self.error_code(again), "NOT_WAITING")

        missing = self.request("DELETE", "/api/waitlist/99999")
        self.assertEqual(missing.status, 404)
        self.assertEqual(self.error_code(missing), "WAITLIST_NOT_FOUND")

    def test_waitlist_capacity(self) -> None:
        for index in range(15):
            response = self.request(
                "POST",
                "/api/waitlist",
                {"name": f"Waiting {index}", "age": 20 + index, "email": f"w{index}@example.com"},
            )
            self.assertEqual(response.status, 201, response.text)
        overflow = self.request(
            "POST", "/api/waitlist", {"name": "Overflow", "age": 30, "email": "overflow@example.com"}
        )
        self.assertEqual(overflow.status, 409)
        self.assertEqual(self.error_code(overflow), "WAITLIST_FULL")
        listing = self.request("GET", "/api/waitlist")
        self.assertEqual(listing.json["count"], 15)
        self.assertEqual(len({e["email"] for e in listing.json["entries"]}), 15)

    # ------------------------------------------------------- cancellation/restore

    def test_cancel_promote_restore_and_checkin(self) -> None:
        self.assertEqual(self.book("Maya", seat_no=1).status, 201)
        self.assertEqual(self.book("Leo", seat_no=2).status, 201)
        waitlist = self.request(
            "POST", "/api/waitlist", {"name": "Nina Patel", "age": 30, "email": "nina@example.com"}
        )
        self.assertEqual(waitlist.status, 201)

        cancel = self.request("POST", "/api/tickets/1001/cancel")
        self.assertEqual(cancel.status, 200)
        self.assertEqual(cancel.json["ticket"]["status"], "cancelled")
        self.assertEqual(cancel.json["refund"], 152.5)
        promoted = cancel.json["promoted_ticket"]
        self.assertEqual(promoted["name"], "Nina Patel")
        self.assertEqual(promoted["seat_no"], 1)
        self.assertEqual(promoted["ticket_id"], 1003)
        self.assertIn("auto-promoted", cancel.json["message"])

        stack = self.request("GET", "/api/stack")
        self.assertEqual(stack.status, 200)
        self.assertEqual(stack.json["depth"], 1)
        self.assertTrue(stack.json["entries"][0]["is_top"])
        self.assertEqual(stack.json["entries"][0]["ticket_id"], 1001)

        detail = self.request("GET", "/api/tickets/1001")
        self.assertTrue(detail.json["in_stack"])
        self.assertEqual(detail.json["stack_entry"]["position_from_top"], 1)

        restore = self.request("POST", "/api/tickets/1001/restore")
        self.assertEqual(restore.status, 200)
        self.assertTrue(restore.json["seat_changed"])
        self.assertEqual(restore.json["previous_seat_label"], "A1")
        self.assertEqual(restore.json["ticket"]["seat_label"], "A3")
        self.assertEqual(restore.json["ticket"]["status"], "confirmed")
        self.assertEqual(self.request("GET", "/api/stack").json["depth"], 0)

        checkin = self.request("POST", "/api/tickets/1003/checkin")
        self.assertEqual(checkin.status, 200)
        self.assertEqual(checkin.json["ticket"]["status"], "checked_in")
        self.assertIsNotNone(checkin.json["ticket"]["checked_in_at"])

        repeat = self.request("POST", "/api/tickets/1003/checkin")
        self.assertEqual(repeat.status, 409)
        self.assertEqual(self.error_code(repeat), "ALREADY_CHECKED_IN")
        self.assertIn("checked_in_at", repeat.json["error"])

        cancel_checked_in = self.request("POST", "/api/tickets/1003/cancel")
        self.assertEqual(cancel_checked_in.status, 409)
        self.assertEqual(self.error_code(cancel_checked_in), "ALREADY_CHECKED_IN")

        cancel_again = self.request("POST", "/api/tickets/1001/cancel")
        self.assertEqual(cancel_again.status, 200)
        already = self.request("POST", "/api/tickets/1001/cancel")
        self.assertEqual(already.status, 409)
        self.assertEqual(self.error_code(already), "ALREADY_CANCELLED")

        dashboard = self.request("GET", "/api/dashboard")
        self.assertEqual(dashboard.json["seats"]["checked_in"], 1)
        self.assertEqual(dashboard.json["stack"]["depth"], 1)
        self.assertEqual(len(dashboard.json["recent_checkins"]), 1)

    def test_cancel_restore_guards(self) -> None:
        missing = self.request("POST", "/api/tickets/99999/cancel")
        self.assertEqual(missing.status, 404)
        self.assertEqual(self.error_code(missing), "TICKET_NOT_FOUND")

        restore_missing = self.request("POST", "/api/tickets/99999/restore")
        self.assertEqual(restore_missing.status, 404)

        self.book("Maya", seat_no=1)
        not_cancelled = self.request("POST", "/api/tickets/1001/restore")
        self.assertEqual(not_cancelled.status, 409)
        self.assertEqual(self.error_code(not_cancelled), "NOT_CANCELLED")

        # Fill every seat, cancel one, rebook the freed seat: restore has no room.
        self.request("POST", "/api/admin/reset", {"confirm": "RESET"})
        for index in range(20):
            self.assertEqual(self.book(f"P{index}", email=f"p{index}@example.com", seat_no=index + 1).status, 201)
        self.assertEqual(self.request("POST", "/api/tickets/1001/cancel").status, 200)
        self.assertEqual(self.book("Filler", email="filler@example.com", seat_no=1).status, 201)
        no_seats = self.request("POST", "/api/tickets/1001/restore")
        self.assertEqual(no_seats.status, 409)
        self.assertEqual(self.error_code(no_seats), "NO_SEATS")

    # -------------------------------------------------------------- search/history

    def test_ticket_search_and_not_found(self) -> None:
        a = self.book("Maya Chen", seat_no=1).json["ticket"]
        b = self.book("Leo Park", seat_no=6).json["ticket"]
        c = self.book("Zoe Kim", seat_no=11).json["ticket"]
        self.request("POST", f"/api/tickets/{b['ticket_id']}/checkin")
        self.request("POST", f"/api/tickets/{c['ticket_id']}/cancel")

        search = self.request("GET", "/api/tickets?q=maya")
        self.assertEqual(search.status, 200)
        self.assertEqual(search.json["total"], 1)
        self.assertEqual(search.json["tickets"][0]["ticket_id"], a["ticket_id"])

        seat_search = self.request("GET", "/api/tickets?q=A1")
        self.assertEqual(seat_search.json["tickets"][0]["seat_no"], 1)

        checked = self.request("GET", "/api/tickets?status=checked_in")
        self.assertEqual(checked.json["total"], 1)
        self.assertEqual(checked.json["tickets"][0]["ticket_id"], b["ticket_id"])

        active = self.request("GET", "/api/tickets?status=active")
        self.assertEqual(active.json["total"], 2)
        cancelled = self.request("GET", "/api/tickets?status=cancelled")
        self.assertEqual(cancelled.json["total"], 1)

        paged = self.request("GET", "/api/tickets?limit=1&offset=1")
        self.assertEqual(len(paged.json["tickets"]), 1)
        self.assertEqual(paged.json["total"], 3)

        invalid = self.request("GET", "/api/tickets?status=nope")
        self.assertEqual(invalid.status, 422)

        missing = self.request("GET", "/api/tickets/999999")
        self.assertEqual(missing.status, 404)
        self.assertEqual(self.error_code(missing), "TICKET_NOT_FOUND")

    def test_history_endpoint(self) -> None:
        self.book("Maya Chen", seat_no=1)
        self.request("POST", "/api/waitlist", {"name": "Nina", "age": 30, "email": "nina@example.com"})
        self.request("POST", "/api/tickets/1001/cancel")

        history = self.request("GET", "/api/history")
        self.assertEqual(history.status, 200)
        self.assertEqual(history.json["total_all"], 4)
        actions = [entry["action"] for entry in history.json["entries"]]
        self.assertEqual(actions[0], "PROMOTED")  # waitlist promotion from cancellation
        self.assertIn("CANCELLED", actions)
        self.assertIn("WAITLISTED", actions)
        self.assertIn("BOOKED", actions)

        filtered = self.request("GET", "/api/history?action=CANCELLED")
        self.assertEqual(filtered.json["total"], 1)
        self.assertEqual(filtered.json["entries"][0]["detail"].startswith("Refund"), True)

        searched = self.request("GET", "/api/history?q=maya")
        self.assertEqual(searched.json["total"], 2)
        self.assertEqual({entry["name"] for entry in searched.json["entries"]}, {"Maya Chen"})

        bad = self.request("GET", "/api/history?action=NOPE")
        self.assertEqual(bad.status, 422)

        with_limit = self.request("GET", "/api/history?limit=2")
        self.assertEqual(len(with_limit.json["entries"]), 2)
        self.assertEqual(with_limit.json["total"], 4)

    def test_dashboard_endpoint(self) -> None:
        self.book("Maya", seat_no=1, promo_code="NEON10")
        self.book("Leo", seat_no=6)
        self.request("POST", "/api/waitlist", {"name": "Nina", "age": 30, "email": "nina@example.com"})
        self.request("POST", "/api/tickets/1001/cancel")
        self.request("POST", "/api/tickets/1002/checkin")

        dashboard = self.request("GET", "/api/dashboard").json
        self.assertEqual(dashboard["seats"]["occupied"], 2)
        self.assertEqual(dashboard["seats"]["confirmed"], 1)
        self.assertEqual(dashboard["seats"]["checked_in"], 1)
        self.assertEqual(dashboard["seats"]["available"], 18)
        self.assertEqual(dashboard["waitlist"]["waiting"], 0)
        self.assertEqual(dashboard["waitlist"]["promoted_total"], 1)
        self.assertEqual(dashboard["stack"]["depth"], 1)
        self.assertEqual(dashboard["tickets"]["issued_total"], 3)
        # Active: Leo on B1 (Premium, $102.50) + Nina promoted to A1 (VIP, $152.50).
        self.assertAlmostEqual(dashboard["revenue"]["active_revenue"], 255.0, places=2)
        self.assertAlmostEqual(dashboard["revenue"]["refunded_amount"], 137.6, places=2)
        self.assertEqual(dashboard["revenue"]["by_tier"]["VIP"]["tickets"], 1)
        self.assertEqual(dashboard["revenue"]["by_tier"]["Premium"]["tickets"], 1)
        self.assertEqual(len(dashboard["recent_checkins"]), 1)
        self.assertEqual(dashboard["recent_checkins"][0]["ticket_id"], 1002)

    # ------------------------------------------------------------ exports/calendar

    def test_calendar_and_csv_exports(self) -> None:
        self.book("Maya Chen", seat_no=3)
        ics = self.request("GET", "/api/tickets/1001/calendar.ics")
        self.assertEqual(ics.status, 200)
        self.assertIn("text/calendar", ics.headers["content-type"])
        self.assertIn("attachment", ics.headers["content-disposition"])
        self.assertIn("BEGIN:VCALENDAR", ics.text)
        self.assertIn("A3", ics.text)
        self.assertIn("kaleido-ticket-1001.ics", ics.headers["content-disposition"])

        tickets_csv = self.request("GET", "/api/export/tickets.csv")
        self.assertEqual(tickets_csv.status, 200)
        self.assertIn("text/csv", tickets_csv.headers["content-type"])
        self.assertIn("attachment", tickets_csv.headers["content-disposition"])
        self.assertIn("ticket_id,name,age,email", tickets_csv.text)
        self.assertIn("Maya Chen", tickets_csv.text)

        history_csv = self.request("GET", "/api/export/history.csv")
        self.assertEqual(history_csv.status, 200)
        self.assertIn("BOOKED", history_csv.text)

        self.request("POST", "/api/tickets/1001/cancel")
        cancelled = self.request("GET", "/api/tickets/1001/calendar.ics")
        self.assertEqual(cancelled.status, 409)
        self.assertEqual(self.error_code(cancelled), "TICKET_CANCELLED")

    # ------------------------------------------------------------------- reset

    def test_reset_endpoint(self) -> None:
        self.book("Maya", seat_no=1)
        self.request("POST", "/api/waitlist", {"name": "Nina", "age": 30, "email": "nina@example.com"})
        self.request("POST", "/api/tickets/1001/cancel")

        refused = self.request("POST", "/api/admin/reset", {"confirm": "nope"})
        self.assertEqual(refused.status, 422)
        self.assertEqual(self.error_code(refused), "RESET_NOT_CONFIRMED")

        reset = self.request("POST", "/api/admin/reset", {"confirm": "RESET"})
        self.assertEqual(reset.status, 200)
        self.assertIn("reset", reset.json["message"].lower())

        seats = self.request("GET", "/api/seats").json
        self.assertEqual(seats["summary"]["occupied"], 0)
        self.assertEqual(seats["summary"]["next_ticket_id"], 1001)
        self.assertEqual(self.request("GET", "/api/waitlist").json["count"], 0)
        self.assertEqual(self.request("GET", "/api/stack").json["depth"], 0)
        self.assertEqual(self.request("GET", "/api/history").json["total_all"], 0)

        fresh = self.book("New Start")
        self.assertEqual(fresh.status, 201)
        self.assertEqual(fresh.json["ticket"]["ticket_id"], 1001)

    # -------------------------------------------------------------- routing/errors

    def test_routing_and_method_errors(self) -> None:
        unknown = self.request("GET", "/api/nope")
        self.assertEqual(unknown.status, 404)
        self.assertEqual(self.error_code(unknown), "NOT_FOUND")

        method = self.request("DELETE", "/api/tickets")
        self.assertEqual(method.status, 405)
        self.assertEqual(self.error_code(method), "METHOD_NOT_ALLOWED")
        self.assertIn("POST", method.headers.get("allow", ""))
        self.assertIn("GET", method.headers.get("allow", ""))

        patch = self.request("PATCH", "/api/tickets")
        self.assertEqual(patch.status, 405)

        static_post = self.request("POST", "/")
        self.assertEqual(static_post.status, 405)

        missing_static = self.request("GET", "/static/nope.css")
        self.assertEqual(missing_static.status, 404)

        traversal = self.request("GET", "/static/../app.py")
        self.assertEqual(traversal.status, 404)
        encoded_traversal = self.request("GET", "/static/%2e%2e/app.py")
        self.assertEqual(encoded_traversal.status, 404)

        not_found_route = self.request("GET", "/nope")
        self.assertEqual(not_found_route.status, 404)

    # --------------------------------------------------------------------- SSE

    def test_sse_broadcasts_updates(self) -> None:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            sock.sendall(
                b"GET /api/stream HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Accept: text/event-stream\r\nConnection: close\r\n\r\n"
            )
            buffer = b""

            def read_until(token: bytes, timeout: float = 5.0) -> None:
                nonlocal buffer
                deadline = time.time() + timeout
                sock.settimeout(timeout)
                while token not in buffer:
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        raise TimeoutError(f"did not receive {token!r}; got {buffer[-500:]!r}")
                    sock.settimeout(remaining)
                    chunk = sock.recv(4096)
                    if not chunk:
                        raise AssertionError(f"SSE connection closed; got {buffer[-500:]!r}")
                    buffer += chunk

            read_until(b"\r\n\r\n")
            read_until(b"event: hello")
            response = self.book("Realtime Guest", seat_no=5)
            self.assertEqual(response.status, 201)
            read_until(b"event: update")
            self.assertIn(b"ticket.booked", buffer)
            self.assertIn(b"Seat A5", buffer)
        finally:
            sock.close()

    def test_security_headers_on_api(self) -> None:
        response = self.request("GET", "/api/seats")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(response.headers.get("x-frame-options"), "DENY")
        self.assertEqual(response.headers.get("cache-control"), "no-store")


class AccessLogAndTimeoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tempdir.name, "log-test.db")
        self.engine = TicketEngine(self.db_path)
        self.broadcaster = Broadcaster()
        self.server = create_server(self.engine, self.broadcaster, port=0, quiet=False)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.broadcaster.close()
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self.tempdir.cleanup()

    def get(self, path: str) -> tuple[int, str]:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            conn.close()

    def test_health_requests_are_not_logged_but_other_requests_are(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            for _ in range(4):
                status, body = self.get("/health")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), {"status": "ok"})
            self.assertEqual(self.get("/api/event")[0], 200)
            self.assertEqual(self.get("/api/health")[0], 200)
        logs = buffer.getvalue()
        self.assertNotIn("GET /health HTTP/1.1", logs)
        self.assertNotIn("POST /health", logs)
        self.assertIn("GET /api/event HTTP/1.1", logs)
        self.assertIn("GET /api/health HTTP/1.1", logs)

    def test_idle_client_timeouts_do_not_print_tracebacks(self) -> None:
        original_timeout = TicketHandler.timeout
        TicketHandler.timeout = 0.25
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stderr(buffer):
                # A client that connects and never sends a complete request.
                silent = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                time.sleep(0.8)
                silent.close()

                # A keep-alive connection that goes idle after a valid request.
                conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
                conn.request("GET", "/api/event")
                response = conn.getresponse()
                response.read()
                self.assertEqual(response.status, 200)
                time.sleep(0.8)
                conn.close()

                # The server must still be healthy afterwards.
                status, body = self.get("/health")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), {"status": "ok"})
                status, _ = self.get("/api/event")
                self.assertEqual(status, 200)
        finally:
            TicketHandler.timeout = original_timeout
        logs = buffer.getvalue()
        self.assertNotIn("Traceback", logs)
        self.assertNotIn("TimeoutError", logs)
        self.assertNotIn("timed out", logs.lower())
        self.assertNotIn("GET /health HTTP/1.1", logs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
