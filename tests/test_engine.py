"""Unit tests for the Bookmark'd ticketing engine.

Run with:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import io
import os
import random
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ticket_core import (  # noqa: E402
    BOOKING_FEE,
    INITIAL_TICKET_ID,
    MAX_HISTORY,
    MAX_SEATS,
    MAX_STACK,
    MAX_WAITLIST,
    TicketEngine,
    TicketError,
    seat_info,
)


def person(name: str = "Ada Lovelace", age: int = 30, email: str | None = None, **extra):
    payload = {
        "name": name,
        "age": age,
        "email": email or f"{name.lower().replace(' ', '.')}@example.com",
        **extra,
    }
    return payload


class EngineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tempdir.name, "bookmarkd-test.db")
        self.engine = TicketEngine(self.db_path)

    def tearDown(self) -> None:
        try:
            self.engine.close()
        finally:
            self.tempdir.cleanup()

    # ------------------------------------------------------------------ basics

    def test_initial_state(self) -> None:
        seats = self.engine.list_seats()
        self.assertEqual(seats["summary"]["total"], MAX_SEATS)
        self.assertEqual(seats["summary"]["available"], MAX_SEATS)
        self.assertEqual(seats["summary"]["occupied"], 0)
        self.assertEqual(seats["summary"]["next_ticket_id"], INITIAL_TICKET_ID)
        self.assertTrue(all(seat["status"] == "available" for seat in seats["seats"]))
        self.assertEqual(seats["seats"][0]["seat_label"], "A1")
        self.assertEqual(seats["seats"][-1]["seat_label"], "D5")
        self.assertEqual(seats["seats"][5]["tier"], "Premium")

        dashboard = self.engine.dashboard()
        self.assertEqual(dashboard["seats"]["available"], 20)
        self.assertEqual(dashboard["waitlist"]["waiting"], 0)
        self.assertEqual(dashboard["stack"]["depth"], 0)
        self.assertEqual(dashboard["tickets"]["issued_total"], 0)
        self.assertEqual(dashboard["revenue"]["active_revenue"], 0.0)

        waitlist = self.engine.list_waitlist()
        self.assertEqual(waitlist["count"], 0)
        self.assertEqual(waitlist["recent_promoted"], [])
        self.assertEqual(self.engine.list_stack()["depth"], 0)
        self.assertEqual(self.engine.list_history()["total_all"], 0)

    def test_booking_auto_assigns_lowest_free_seat(self) -> None:
        first = self.engine.book(person("Ada Lovelace"))["ticket"]
        second = self.engine.book(person("Grace Hopper"))["ticket"]
        self.assertEqual(first["ticket_id"], 1001)
        self.assertEqual(second["ticket_id"], 1002)
        self.assertEqual(first["seat_no"], 1)
        self.assertEqual(first["seat_label"], "A1")
        self.assertEqual(second["seat_label"], "A2")
        self.assertEqual(first["status"], "confirmed")
        self.assertEqual(first["tier"], "VIP")
        self.assertEqual(first["base_price"], 149.0)
        self.assertEqual(first["fee"], BOOKING_FEE)
        self.assertEqual(first["total_paid"], round(149.0 + BOOKING_FEE, 2))
        self.assertEqual(first["email"], "ada.lovelace@example.com")

        seats = self.engine.list_seats()
        self.assertEqual(seats["summary"]["available"], 18)
        self.assertEqual(seats["summary"]["confirmed"], 2)
        self.assertEqual(self.engine.dashboard()["revenue"]["active_revenue"], 305.0)
        self.assertEqual(self.engine.list_history()["total_all"], 2)

    def test_booking_specific_seat_with_promo(self) -> None:
        result = self.engine.book(
            person(
                "Maya Chen",
                email="Maya.Chen@Example.com",
                phone="+1 555 010 2030",
                seat_no=11,
                promo_code="neon10",
            )
        )
        ticket = result["ticket"]
        self.assertEqual(ticket["seat_no"], 11)
        self.assertEqual(ticket["seat_label"], "C1")
        self.assertEqual(ticket["tier"], "Standard")
        self.assertEqual(ticket["base_price"], 59.0)
        self.assertEqual(ticket["discount"], 5.9)
        self.assertEqual(ticket["total_paid"], 56.6)
        self.assertEqual(ticket["promo_code"], "NEON10")
        self.assertEqual(ticket["email"], "maya.chen@example.com")
        self.assertEqual(ticket["seat_tier"], "Standard")

    def test_validation_errors(self) -> None:
        cases = [
            ({"name": "A", "age": 30, "email": "a@example.com"}, "name"),
            ({"name": "<script>", "age": 30, "email": "a@example.com"}, "name"),
            ({"name": "Ada", "age": 0, "email": "a@example.com"}, "age"),
            ({"name": "Ada", "age": 121, "email": "a@example.com"}, "age"),
            ({"name": "Ada", "age": "30", "email": "a@example.com"}, "age"),
            ({"name": "Ada", "age": True, "email": "a@example.com"}, "age"),
            ({"name": "Ada", "age": 30, "email": "not-an-email"}, "email"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "phone": "12"}, "phone"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "promo_code": "NOPE"}, "promo_code"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "seat_no": 0}, "seat_no"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "seat_no": 21}, "seat_no"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "seat_no": True}, "seat_no"),
            ({"name": "Ada", "age": 30, "email": "a@example.com", "seat_no": "3"}, "seat_no"),
            ([], None),
        ]
        for payload, field in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(TicketError) as ctx:
                    self.engine.book(payload)
                self.assertIn(ctx.exception.status, (400, 422))
                if field:
                    self.assertEqual(ctx.exception.details.get("field"), field)
        self.assertEqual(self.engine.list_seats()["summary"]["occupied"], 0)
        self.assertEqual(self.engine.list_history()["total_all"], 0)

    def test_booking_seat_conflict(self) -> None:
        self.engine.book(person("Ada", seat_no=1))
        with self.assertRaises(TicketError) as ctx:
            self.engine.book(person("Grace", seat_no=1))
        self.assertEqual(ctx.exception.code, "SEAT_TAKEN")
        self.assertEqual(ctx.exception.status, 409)
        result = self.engine.book(person("Grace", seat_no=2))
        self.assertEqual(result["ticket"]["seat_no"], 2)

    def test_sold_out(self) -> None:
        for index in range(MAX_SEATS):
            self.engine.book(person(f"Passenger {index}", email=f"p{index}@example.com"))
        with self.assertRaises(TicketError) as ctx:
            self.engine.book(person("Too Late", email="late@example.com"))
        self.assertEqual(ctx.exception.code, "SOLD_OUT")
        summary = self.engine.list_seats()["summary"]
        self.assertEqual(summary["occupied"], 20)
        self.assertEqual(summary["available"], 0)
        self.assertEqual(self.engine.dashboard()["tickets"]["issued_total"], 20)

    # --------------------------------------------------------------- waitlist

    def test_waitlist_fifo_capacity_and_duplicates(self) -> None:
        for index in range(MAX_WAITLIST):
            result = self.engine.join_waitlist(person(f"Waiting {index}", email=f"w{index}@example.com"))
            self.assertEqual(result["entry"]["position"], index + 1)

        with self.assertRaises(TicketError) as ctx:
            self.engine.join_waitlist(person("Overflow", email="overflow@example.com"))
        self.assertEqual(ctx.exception.code, "WAITLIST_FULL")
        self.assertEqual(ctx.exception.status, 409)

        # Duplicate email only matters while the earlier entry is still waiting.
        self.engine.leave_waitlist(1)
        duplicate = self.engine.join_waitlist(person("Waiting 0 again", email="w0@example.com"))
        self.assertEqual(duplicate["entry"]["position"], MAX_WAITLIST)

        listed = self.engine.list_waitlist()
        self.assertEqual(listed["capacity"], MAX_WAITLIST)
        self.assertEqual(listed["count"], MAX_WAITLIST)
        positions = [entry["position"] for entry in listed["entries"]]
        self.assertEqual(positions, list(range(1, MAX_WAITLIST + 1)))
        self.assertEqual(len({entry["email"] for entry in listed["entries"]}), MAX_WAITLIST)

        # Joining with the email of somebody promoted should be possible.
        # (Promotions happen on cancellation; tested separately.)

    def test_waitlist_duplicate_email(self) -> None:
        self.engine.join_waitlist(person("Ava", email="ava@example.com"))
        with self.assertRaises(TicketError) as ctx:
            self.engine.join_waitlist(person("Ava Again", email="AVA@example.com"))
        self.assertEqual(ctx.exception.code, "ALREADY_WAITLISTED")
        self.assertEqual(ctx.exception.details.get("position"), 1)

    def test_leave_waitlist_keeps_order(self) -> None:
        for name in ("Ava", "Ben", "Cara"):
            self.engine.join_waitlist(person(name, email=f"{name.lower()}@example.com"))
        result = self.engine.leave_waitlist(2)
        self.assertEqual(result["entry"]["status"], "left")
        listed = self.engine.list_waitlist()
        self.assertEqual([entry["name"] for entry in listed["entries"]], ["Ava", "Cara"])
        self.assertEqual([entry["position"] for entry in listed["entries"]], [1, 2])
        with self.assertRaises(TicketError) as ctx:
            self.engine.leave_waitlist(2)
        self.assertEqual(ctx.exception.code, "NOT_WAITING")
        actions = [entry["action"] for entry in self.engine.list_history()["entries"]]
        self.assertIn("LEFT_WAITLIST", actions)

    # ------------------------------------------------------ cancellation/restore

    def test_cancel_promotes_fifo_and_refunds(self) -> None:
        self.engine.book(person("Ada", seat_no=1))
        self.engine.book(person("Ben", seat_no=2))
        self.engine.join_waitlist(person("Carol", email="carol@example.com"))
        self.engine.join_waitlist(person("Dan", email="dan@example.com"))

        result = self.engine.cancel_ticket(1001)
        self.assertEqual(result["ticket"]["status"], "cancelled")
        self.assertEqual(result["refund"], 152.5)
        promoted = result["promoted_ticket"]
        self.assertIsNotNone(promoted)
        self.assertEqual(promoted["name"], "Carol")
        self.assertEqual(promoted["seat_no"], 1)
        self.assertEqual(promoted["ticket_id"], 1003)
        self.assertTrue(promoted["promoted_from_waitlist"])

        waitlist = self.engine.list_waitlist()
        self.assertEqual(waitlist["count"], 1)
        self.assertEqual(waitlist["entries"][0]["name"], "Dan")
        self.assertEqual(waitlist["entries"][0]["position"], 1)
        self.assertEqual(len(waitlist["recent_promoted"]), 1)
        self.assertEqual(waitlist["recent_promoted"][0]["ticket_id"], 1003)

        stack = self.engine.list_stack()
        self.assertEqual(stack["depth"], 1)
        self.assertTrue(stack["entries"][0]["is_top"])
        self.assertEqual(stack["entries"][0]["refund_amount"], 152.5)

        seats = self.engine.list_seats()
        self.assertEqual(seats["summary"]["occupied"], 2)
        self.assertEqual(seats["summary"]["available"], 18)
        self.assertEqual([s["seat_no"] for s in seats["seats"] if s["status"] == "available"], list(range(3, 21)))

        actions = [entry["action"] for entry in self.engine.list_history()["entries"]]
        self.assertEqual(actions.count("CANCELLED"), 1)
        self.assertEqual(actions.count("PROMOTED"), 1)

        refunded = self.engine.dashboard()["revenue"]["refunded_amount"]
        self.assertEqual(refunded, 152.5)

    def test_cancel_guards(self) -> None:
        ticket = self.engine.book(person("Ada"))["ticket"]
        with self.assertRaises(TicketError) as ctx:
            self.engine.cancel_ticket(999999)
        self.assertEqual(ctx.exception.code, "TICKET_NOT_FOUND")

        self.engine.checkin_ticket(ticket["ticket_id"])
        with self.assertRaises(TicketError) as ctx:
            self.engine.cancel_ticket(ticket["ticket_id"])
        self.assertEqual(ctx.exception.code, "ALREADY_CHECKED_IN")

        second = self.engine.book(person("Ben"))["ticket"]
        self.engine.cancel_ticket(second["ticket_id"])
        with self.assertRaises(TicketError) as ctx:
            self.engine.cancel_ticket(second["ticket_id"])
        self.assertEqual(ctx.exception.code, "ALREADY_CANCELLED")

    def test_stack_capacity(self) -> None:
        for index in range(MAX_SEATS):
            self.engine.book(person(f"P{index}", email=f"p{index}@example.com"))
        for ticket_id in range(1001, 1021):
            self.engine.cancel_ticket(ticket_id)
        self.assertEqual(self.engine.list_stack()["depth"], MAX_STACK)

        for index in range(MAX_SEATS):
            self.engine.book(person(f"Q{index}", email=f"q{index}@example.com"))
        with self.assertRaises(TicketError) as ctx:
            self.engine.cancel_ticket(1021)
        self.assertEqual(ctx.exception.code, "STACK_FULL")
        self.assertEqual(ctx.exception.status, 409)

    def test_restore_reuses_seat_and_reverses_refund(self) -> None:
        ticket = self.engine.book(person("Ada", seat_no=1))["ticket"]
        cancel = self.engine.cancel_ticket(ticket["ticket_id"])
        self.assertEqual(cancel["refund"], ticket["total_paid"])
        detail = self.engine.get_ticket_detail(ticket["ticket_id"])
        self.assertTrue(detail["in_stack"])
        self.assertEqual(detail["stack_entry"]["position_from_top"], 1)

        restored = self.engine.restore_ticket(ticket["ticket_id"])
        self.assertFalse(restored["seat_changed"])
        self.assertEqual(restored["ticket"]["seat_no"], 1)
        self.assertEqual(restored["ticket"]["status"], "confirmed")
        self.assertEqual(self.engine.list_stack()["depth"], 0)
        self.assertEqual(self.engine.dashboard()["revenue"]["refunded_amount"], 0.0)
        self.assertEqual(self.engine.dashboard()["revenue"]["active_revenue"], ticket["total_paid"])
        actions = [entry["action"] for entry in self.engine.get_ticket_detail(ticket["ticket_id"])["history"]]
        self.assertEqual(actions[-1], "RESTORED")

        with self.assertRaises(TicketError) as ctx:
            self.engine.restore_ticket(ticket["ticket_id"])
        self.assertEqual(ctx.exception.code, "NOT_CANCELLED")

    def test_restore_prefers_same_tier_seat(self) -> None:
        self.engine.book(person("VIP 1", email="v1@example.com", seat_no=1))
        standard = self.engine.book(person("Standard", email="std@example.com", seat_no=11))["ticket"]
        self.engine.cancel_ticket(standard["ticket_id"])
        # Rebook the original seat, leaving low-numbered VIP seats and other
        # Standard seats free. Restore should prefer the same tier (C2) over A2.
        self.engine.book(person("Rebook", email="rebook@example.com", seat_no=11))
        restored = self.engine.restore_ticket(standard["ticket_id"])
        self.assertTrue(restored["seat_changed"])
        self.assertEqual(restored["previous_seat_no"], 11)
        self.assertEqual(restored["ticket"]["seat_no"], 12)
        self.assertEqual(restored["ticket"]["seat_label"], "C2")
        self.assertEqual(restored["ticket"]["tier"], "Standard")
        self.assertEqual(restored["ticket"]["total_paid"], standard["total_paid"])

    def test_restore_when_original_seat_taken_and_no_same_tier(self) -> None:
        # Fill every seat, then cancel a VIP ticket and take its seat again.
        for index in range(MAX_SEATS):
            self.engine.book(person(f"P{index}", email=f"p{index}@example.com", seat_no=index + 1))
        victim = self.engine.get_ticket(1001)  # A1, VIP
        self.engine.cancel_ticket(victim["ticket_id"])
        self.engine.book(person("Filler", email="filler@example.com", seat_no=1))

        # No seat is free yet, so restoring cannot work.
        with self.assertRaises(TicketError) as ctx:
            self.engine.restore_ticket(victim["ticket_id"])
        self.assertEqual(ctx.exception.code, "NO_SEATS")

        # Free a Premium seat. All VIP and Standard seats are still occupied,
        # so the guest falls back to the first free seat overall (B1) and pays
        # the original VIP price.
        self.engine.cancel_ticket(1006)  # B1, Premium
        restored = self.engine.restore_ticket(victim["ticket_id"])
        self.assertTrue(restored["seat_changed"])
        self.assertEqual(restored["previous_seat_no"], 1)
        self.assertEqual(restored["ticket"]["seat_no"], 6)
        self.assertEqual(restored["ticket"]["seat_label"], "B1")
        self.assertEqual(restored["ticket"]["tier"], "VIP")
        self.assertEqual(restored["ticket"]["total_paid"], victim["total_paid"])

    def test_restore_no_seats(self) -> None:
        for index in range(MAX_SEATS):
            self.engine.book(person(f"P{index}", email=f"p{index}@example.com"))
        self.engine.cancel_ticket(1001)
        self.engine.book(person("Refill", email="refill@example.com", seat_no=1))
        with self.assertRaises(TicketError) as ctx:
            self.engine.restore_ticket(1001)
        self.assertEqual(ctx.exception.code, "NO_SEATS")
        self.assertEqual(ctx.exception.status, 409)

    def test_stack_lifo_and_arbitrary_restore(self) -> None:
        self.engine.book(person("Ada", seat_no=1))
        self.engine.book(person("Ben", seat_no=2))
        self.engine.cancel_ticket(1001)
        self.engine.cancel_ticket(1002)
        stack = self.engine.list_stack()
        self.assertEqual([entry["ticket_id"] for entry in stack["entries"]], [1002, 1001])
        self.assertTrue(stack["entries"][0]["is_top"])
        self.assertFalse(stack["entries"][1]["is_top"])

        restored = self.engine.restore_ticket(1001)  # non-top restore
        self.assertEqual(restored["ticket"]["status"], "confirmed")
        stack = self.engine.list_stack()
        self.assertEqual([entry["ticket_id"] for entry in stack["entries"]], [1002])
        self.assertTrue(stack["entries"][0]["is_top"])
        self.assertEqual(self.engine.restore_ticket(1002)["ticket"]["status"], "confirmed")
        self.assertEqual(self.engine.list_stack()["depth"], 0)

    # ----------------------------------------------------------------- check-in

    def test_checkin_rules(self) -> None:
        ticket = self.engine.book(person("Ada"))["ticket"]
        result = self.engine.checkin_ticket(ticket["ticket_id"])
        self.assertEqual(result["ticket"]["status"], "checked_in")
        self.assertIsNotNone(result["ticket"]["checked_in_at"])
        with self.assertRaises(TicketError) as ctx:
            self.engine.checkin_ticket(ticket["ticket_id"])
        self.assertEqual(ctx.exception.code, "ALREADY_CHECKED_IN")

        dashboard = self.engine.dashboard()
        self.assertEqual(dashboard["seats"]["checked_in"], 1)
        self.assertEqual(dashboard["seats"]["occupied"], 1)
        self.assertEqual(len(dashboard["recent_checkins"]), 1)
        self.assertEqual(dashboard["recent_checkins"][0]["ticket_id"], ticket["ticket_id"])

        with self.assertRaises(TicketError) as ctx:
            self.engine.cancel_ticket(ticket["ticket_id"])
        self.assertEqual(ctx.exception.code, "ALREADY_CHECKED_IN")

        cancelled = self.engine.book(person("Ben"))["ticket"]
        self.engine.cancel_ticket(cancelled["ticket_id"])
        with self.assertRaises(TicketError) as ctx:
            self.engine.checkin_ticket(cancelled["ticket_id"])
        self.assertEqual(ctx.exception.code, "TICKET_CANCELLED")

    # ------------------------------------------------------------------ history

    def test_history_cap_keeps_latest_500(self) -> None:
        ticket = self.engine.book(person("Ada"))["ticket"]
        for _ in range(260):
            self.engine.cancel_ticket(ticket["ticket_id"])
            self.engine.restore_ticket(ticket["ticket_id"])
        history = self.engine.list_history(limit=500)
        self.assertEqual(history["total_all"], MAX_HISTORY)
        self.assertEqual(history["total"], MAX_HISTORY)
        self.assertEqual(len(history["entries"]), MAX_HISTORY)
        # Newest first: the most recent operation was a restore, and the
        # original BOOKED record (plus the oldest 20 cancellation records)
        # has been trimmed away.
        self.assertEqual(history["entries"][0]["action"], "RESTORED")
        self.assertEqual(history["entries"][-1]["action"], "CANCELLED")
        actions = {entry["action"] for entry in history["entries"]}
        self.assertEqual(actions, {"CANCELLED", "RESTORED"})

    def test_history_filters_and_search(self) -> None:
        self.engine.book(person("Maya Chen", seat_no=1))
        self.engine.join_waitlist(person("Nina Patel", email="nina@example.com"))
        history = self.engine.list_history(action="BOOKED")
        self.assertEqual(history["total"], 1)
        self.assertEqual(history["entries"][0]["name"], "Maya Chen")
        self.assertEqual(self.engine.list_history(action="WAITLISTED")["total"], 1)
        self.assertEqual(self.engine.list_history(q="A1")["total"], 1)
        self.assertEqual(self.engine.list_history(q="1001")["total"], 1)
        self.assertEqual(self.engine.list_history(q="maya")["total"], 1)
        with self.assertRaises(TicketError):
            self.engine.list_history(action="NOPE")

    # ---------------------------------------------------------------- searching

    def test_search_tickets_and_status_filters(self) -> None:
        a = self.engine.book(person("Maya Chen", email="maya@example.com", seat_no=1))["ticket"]
        b = self.engine.book(person("Leo Park", email="leo@example.com", seat_no=6))["ticket"]
        c = self.engine.book(person("Zoe Kim", email="zoe@example.com", seat_no=11))["ticket"]
        self.engine.checkin_ticket(b["ticket_id"])
        self.engine.cancel_ticket(c["ticket_id"])

        self.assertEqual(self.engine.search_tickets(q="maya")["total"], 1)
        self.assertEqual(self.engine.search_tickets(q="A1")["tickets"][0]["ticket_id"], a["ticket_id"])
        self.assertEqual(self.engine.search_tickets(q="6")["tickets"][0]["ticket_id"], b["ticket_id"])
        self.assertEqual(self.engine.search_tickets(q=str(b["ticket_id"]))["total"], 1)
        self.assertEqual(self.engine.search_tickets(status="checked_in")["total"], 1)
        self.assertEqual(self.engine.search_tickets(status="cancelled")["total"], 1)
        self.assertEqual(self.engine.search_tickets(status="active")["total"], 2)
        self.assertEqual(self.engine.search_tickets(status="all")["total"], 3)
        page = self.engine.search_tickets(status="all", limit=1, offset=1)
        self.assertEqual(len(page["tickets"]), 1)
        self.assertEqual(page["total"], 3)
        with self.assertRaises(TicketError):
            self.engine.search_tickets(status="nope")
        with self.assertRaises(TicketError):
            self.engine.search_tickets(limit=0)

    # -------------------------------------------------------- exports/calendar

    def test_exports_and_calendar(self) -> None:
        self.engine.book(
            person("=SUM(A1:A2)", email="csv@example.com", phone="+1 555 010 2030", seat_no=1, promo_code="NEON10")
        )
        csv_text = self.engine.export_tickets_csv()
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["seat_label"], "A1")
        self.assertTrue(rows[0]["name"].startswith("'="))
        self.assertEqual(rows[0]["status"], "confirmed")

        history_csv = self.engine.export_history_csv()
        self.assertIn("BOOKED", history_csv)
        self.assertIn("ticket_id", history_csv.splitlines()[0])

        ics, filename = self.engine.calendar_ics(1001)
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("BEGIN:VEVENT", ics)
        self.assertIn("A1", ics)
        self.assertIn("Ticket #1001", ics)
        self.assertTrue(filename.endswith(".ics"))

        self.engine.cancel_ticket(1001)
        with self.assertRaises(TicketError) as ctx:
            self.engine.calendar_ics(1001)
        self.assertEqual(ctx.exception.code, "TICKET_CANCELLED")

    # --------------------------------------------------------------- persistence

    def test_persistence_across_restart(self) -> None:
        self.engine.book(person("Ada", seat_no=1))
        self.engine.book(person("Ben", seat_no=2))
        self.engine.join_waitlist(person("Carol", email="carol@example.com"))
        self.engine.cancel_ticket(1001)
        # Cancellation promotes Carol into seat 1 with ticket 1003.
        self.engine.close()

        reopened = TicketEngine(self.db_path)
        try:
            seats = reopened.list_seats()
            self.assertEqual(seats["summary"]["occupied"], 2)
            self.assertEqual(seats["summary"]["next_ticket_id"], 1004)
            self.assertEqual(reopened.list_waitlist()["count"], 0)
            self.assertEqual(reopened.list_stack()["depth"], 1)
            self.assertGreaterEqual(reopened.list_history()["total_all"], 5)
            ticket = reopened.get_ticket(1003)
            self.assertEqual(ticket["name"], "Carol")
            self.assertEqual(ticket["seat_no"], 1)
        finally:
            reopened.close()
        self.engine = TicketEngine(self.db_path)  # so tearDown has an open engine

    def test_reset_clears_everything_and_resets_sequences(self) -> None:
        self.engine.book(person("Ada", seat_no=1))
        self.engine.join_waitlist(person("Carol", email="carol@example.com"))
        self.engine.cancel_ticket(1001)
        with self.assertRaises(TicketError) as ctx:
            self.engine.reset("nope")
        self.assertEqual(ctx.exception.code, "RESET_NOT_CONFIRMED")

        result = self.engine.reset("RESET")
        self.assertIn("reset", result["message"].lower())
        self.assertEqual(self.engine.list_seats()["summary"]["next_ticket_id"], 1001)
        self.assertEqual(self.engine.list_seats()["summary"]["occupied"], 0)
        self.assertEqual(self.engine.list_waitlist()["count"], 0)
        self.assertEqual(self.engine.list_stack()["depth"], 0)
        self.assertEqual(self.engine.list_history()["total_all"], 0)

        ticket = self.engine.book(person("New Start"))["ticket"]
        self.assertEqual(ticket["ticket_id"], 1001)
        entry = self.engine.join_waitlist(person("Queue", email="queue@example.com"))["entry"]
        self.assertEqual(entry["id"], 1)
        self.assertEqual(entry["position"], 1)

    # --------------------------------------------------------------- concurrency

    def test_concurrent_requests_for_same_seat_have_one_winner(self) -> None:
        def attempt(index: int):
            try:
                return ("ok", self.engine.book(person(f"Racer {index}", email=f"racer{index}@example.com", seat_no=1)))
            except TicketError as exc:
                return (exc.code, exc)

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(attempt, range(50)))
        winners = [value for status, value in results if status == "ok"]
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0]["ticket"]["seat_no"], 1)
        self.assertTrue(all(status == "SEAT_TAKEN" for status, _ in results if status != "ok"))

    def test_concurrent_booking_never_double_books(self) -> None:
        def attempt(index: int):
            try:
                return ("ok", self.engine.book(person(f"Racer {index}", email=f"racer{index}@example.com")))
            except TicketError as exc:
                return (exc.code, exc)

        with ThreadPoolExecutor(max_workers=24) as pool:
            results = list(pool.map(attempt, range(120)))
        successes = [value for status, value in results if status == "ok"]
        failures = [status for status, _ in results if status != "ok"]
        self.assertEqual(len(successes), 20)
        self.assertEqual(len(failures), 100)
        self.assertTrue(all(status == "SOLD_OUT" for status in failures))
        seat_numbers = [result["ticket"]["seat_no"] for result in successes]
        ticket_ids = [result["ticket"]["ticket_id"] for result in successes]
        self.assertEqual(sorted(seat_numbers), list(range(1, 21)))
        self.assertEqual(sorted(ticket_ids), list(range(1001, 1021)))
        self.assertEqual(self.engine.list_seats()["summary"]["available"], 0)

    def test_concurrent_waitlist_and_churn_invariants(self) -> None:
        def join(index: int):
            try:
                return ("ok", self.engine.join_waitlist(person(f"Wait {index}", email=f"wait{index}@example.com")))
            except TicketError as exc:
                return (exc.code, exc)

        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(join, range(40)))
        successes = [value for status, value in results if status == "ok"]
        self.assertEqual(len(successes), MAX_WAITLIST)
        self.assertTrue(all(status == "WAITLIST_FULL" for status, _ in results if status != "ok"))

        # Randomised but valid operations: book, cancel, restore, check-in.
        rng = random.Random(42)
        for _ in range(150):
            try:
                action = rng.choice(["book", "cancel", "restore", "checkin", "waitlist_leave"])
                if action == "book":
                    try:
                        self.engine.book(person(f"Mix {rng.randrange(10000)}", email=f"mix{rng.randrange(10000)}@example.com"))
                    except TicketError:
                        pass
                elif action == "cancel":
                    active = self.engine.search_tickets(status="active", limit=500)["tickets"]
                    if active:
                        try:
                            self.engine.cancel_ticket(rng.choice(active)["ticket_id"])
                        except TicketError:
                            pass
                elif action == "restore":
                    stack = self.engine.list_stack()["entries"]
                    if stack:
                        try:
                            self.engine.restore_ticket(rng.choice(stack)["ticket_id"])
                        except TicketError:
                            pass
                elif action == "checkin":
                    active = self.engine.search_tickets(status="confirmed", limit=500)["tickets"]
                    if active:
                        try:
                            self.engine.checkin_ticket(rng.choice(active)["ticket_id"])
                        except TicketError:
                            pass
                else:
                    waiting = self.engine.list_waitlist()["entries"]
                    if waiting:
                        try:
                            self.engine.leave_waitlist(rng.choice(waiting)["id"])
                        except TicketError:
                            pass
            except TicketError:
                pass
            self._assert_invariants()

    def _assert_invariants(self) -> None:
        seats = self.engine.list_seats()
        summary = seats["summary"]
        self.assertEqual(summary["total"], 20)
        self.assertEqual(summary["confirmed"] + summary["checked_in"], summary["occupied"])
        self.assertEqual(summary["occupied"] + summary["available"], 20)
        active_tickets = self.engine.search_tickets(status="active", limit=500)["tickets"]
        self.assertEqual(len(active_tickets), summary["occupied"])
        self.assertEqual(len({t["seat_no"] for t in active_tickets}), summary["occupied"])
        self.assertEqual(len({t["ticket_id"] for t in active_tickets}), summary["occupied"])
        self.assertTrue(all(1 <= t["seat_no"] <= 20 for t in active_tickets))
        self.assertTrue(all(t["status"] in ("confirmed", "checked_in") for t in active_tickets))

        stack = self.engine.list_stack()
        self.assertLessEqual(stack["depth"], MAX_STACK)
        stack_ids = [entry["ticket_id"] for entry in stack["entries"]]
        self.assertEqual(len(stack_ids), len(set(stack_ids)))
        for ticket_id in stack_ids:
            self.assertEqual(self.engine.get_ticket(ticket_id)["status"], "cancelled")

        waitlist = self.engine.list_waitlist()
        self.assertLessEqual(waitlist["count"], MAX_WAITLIST)
        self.assertEqual(len({entry["email"] for entry in waitlist["entries"]}), waitlist["count"])

        history = self.engine.list_history(limit=500)
        self.assertLessEqual(history["total_all"], MAX_HISTORY)
        self.assertEqual(history["total_all"], len(history["entries"]))

        dashboard = self.engine.dashboard()
        self.assertEqual(dashboard["seats"]["occupied"], summary["occupied"])
        self.assertEqual(dashboard["seats"]["confirmed"], summary["confirmed"])
        self.assertEqual(dashboard["waitlist"]["waiting"], waitlist["count"])
        self.assertEqual(dashboard["stack"]["depth"], stack["depth"])
        self.assertAlmostEqual(
            dashboard["revenue"]["active_revenue"],
            round(sum(ticket["total_paid"] for ticket in active_tickets), 2),
            places=2,
        )

    # -------------------------------------------------------------- seat helpers

    def test_seat_helpers(self) -> None:
        from ticket_core import seat_label, seat_no_from_label

        self.assertEqual(seat_label(1), "A1")
        self.assertEqual(seat_label(5), "A5")
        self.assertEqual(seat_label(6), "B1")
        self.assertEqual(seat_label(20), "D5")
        self.assertEqual(seat_label(0), "")
        self.assertEqual(seat_label(21), "")
        self.assertEqual(seat_no_from_label("A1"), 1)
        self.assertEqual(seat_no_from_label("d5"), 20)
        self.assertIsNone(seat_no_from_label("E1"))
        self.assertIsNone(seat_no_from_label("A6"))
        self.assertEqual(seat_info(12)["seat_label"], "C2")
        self.assertEqual(seat_info(12)["tier"], "Standard")


if __name__ == "__main__":
    unittest.main(verbosity=2)
