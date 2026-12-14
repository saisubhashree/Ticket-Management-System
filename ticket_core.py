"""Bookmark'd ticket booking engine.

A SQLite-backed evolution of the original C console Ticket Booking Management
System.  It keeps the same core model and limits, and extends them for real
web use:

* 20 reserved seats (rows A-D, 5 seats each) with tiered pricing (VIP /
  Premium / Standard) and an optional promo code.
* FIFO waiting list of 15 (the original circular queue) with automatic
  promotion of the first in line when a seat is freed.
* LIFO stack of up to 20 cancelled tickets that can be restored.  Restoring
  reverses the refund; the original seat is reused when free, otherwise the
  first free seat is assigned.
* Persistent history of the latest 500 operations.
* Door check-in, search, dashboard analytics, CSV export and calendar invites.

Only the Python standard library is used.
"""

from __future__ import annotations

import csv
import io
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

MAX_SEATS = 20
MAX_WAITLIST = 15
MAX_HISTORY = 500
MAX_STACK = 20
INITIAL_TICKET_ID = 1001
BOOKING_FEE = 3.50
SEATS_PER_ROW = 5

EVENT: dict[str, Any] = {
    "brand": "Bookmark'd",
    "title": "KALEIDO",
    "tagline": "Live in Concert · World Tour 2027",
    "venue": "Aurora Arena · Main Hall",
    "city": "San Francisco, CA",
    "date": "2027-06-19T19:30:00",
    "doors": "2027-06-19T18:30:00",
    "date_label": "Saturday, June 19, 2027 · 7:30 PM",
    "doors_label": "Doors open at 6:30 PM",
    "currency": "USD",
    "currency_symbol": "$",
    "fee_per_ticket": BOOKING_FEE,
    "genre": "Live music · One night only",
}

TIERS: list[dict[str, Any]] = [
    {"name": "VIP", "price": 149.0, "rows": ["A"], "perk": "Front row · early entry + tour poster", "color": "#fbbf24"},
    {"name": "Premium", "price": 99.0, "rows": ["B"], "perk": "Priority floor access", "color": "#c084fc"},
    {"name": "Standard", "price": 59.0, "rows": ["C", "D"], "perk": "Reserved seating", "color": "#22d3ee"},
]

ROWS: list[dict[str, Any]] = [
    {"row": "A", "tier": "VIP", "price": 149.0, "seats": 5, "first_seat_no": 1},
    {"row": "B", "tier": "Premium", "price": 99.0, "seats": 5, "first_seat_no": 6},
    {"row": "C", "tier": "Standard", "price": 59.0, "seats": 5, "first_seat_no": 11},
    {"row": "D", "tier": "Standard", "price": 59.0, "seats": 5, "first_seat_no": 16},
]

PROMOS: dict[str, int] = {"NEON10": 10, "ENCORE20": 20}

STATUS_CONFIRMED = "confirmed"
STATUS_CHECKED_IN = "checked_in"
STATUS_CANCELLED = "cancelled"
ACTIVE_STATUSES = (STATUS_CONFIRMED, STATUS_CHECKED_IN)

HISTORY_ACTIONS = (
    "BOOKED",
    "WAITLISTED",
    "PROMOTED",
    "CANCELLED",
    "RESTORED",
    "CHECKED_IN",
    "LEFT_WAITLIST",
)

ROW_LETTERS = "".join(row["row"] for row in ROWS)
_TIER_BY_NAME = {tier["name"]: tier for tier in TIERS}
_ROW_BY_LETTER = {row["row"]: row for row in ROWS}


# --------------------------------------------------------------------------
# Errors and helpers
# --------------------------------------------------------------------------


class TicketError(Exception):
    """A domain error that maps directly onto an HTTP error response."""

    def __init__(self, code: str, message: str, status: int = 400, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        for key, value in self.details.items():
            if value is not None:
                payload[key] = value
        return payload


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _money(value: Any) -> float:
    return round(float(value or 0) + 0.0, 2)


def _clean(value: float) -> float:
    value = round(float(value), 2)
    return 0.0 if value == 0 else value


def public_event() -> dict[str, Any]:
    """Public event configuration, tiers, promos and system limits."""
    return {
        **EVENT,
        "tiers": [dict(tier) for tier in TIERS],
        "rows": [dict(row) for row in ROWS],
        "promos": [
            {"code": code, "percent": percent, "label": f"{percent}% off"}
            for code, percent in PROMOS.items()
        ],
        "limits": {
            "seats": MAX_SEATS,
            "waitlist": MAX_WAITLIST,
            "history": MAX_HISTORY,
            "stack": MAX_STACK,
            "initial_ticket_id": INITIAL_TICKET_ID,
            "seats_per_row": SEATS_PER_ROW,
        },
    }


def seat_info(seat_no: Any) -> dict[str, Any]:
    """Return the immutable description of a seat (1..20)."""
    if isinstance(seat_no, bool) or not isinstance(seat_no, int) or not 1 <= seat_no <= MAX_SEATS:
        raise TicketError(
            "VALIDATION_ERROR",
            f"Seat number must be a whole number between 1 and {MAX_SEATS}.",
            422,
            field="seat_no",
        )
    row_index = (seat_no - 1) // SEATS_PER_ROW
    col = (seat_no - 1) % SEATS_PER_ROW + 1
    row = ROWS[row_index]
    return {
        "seat_no": seat_no,
        "seat_label": f"{row['row']}{col}",
        "row": row["row"],
        "col": col,
        "tier": row["tier"],
        "price": row["price"],
    }


def seat_label(seat_no: Any) -> str:
    """Human label such as ``A3`` for a seat number, or an empty string."""
    if isinstance(seat_no, bool) or not isinstance(seat_no, int):
        return ""
    if not 1 <= seat_no <= MAX_SEATS:
        return ""
    return seat_info(seat_no)["seat_label"]


def seat_no_from_label(label: Any) -> int | None:
    """Parse a seat label such as ``A3`` back into its seat number."""
    if not isinstance(label, str):
        return None
    match = re.fullmatch(r"\s*([A-Za-z])\s*-?\s*([1-9])\s*", label)
    if not match:
        return None
    row = match.group(1).upper()
    col = int(match.group(2))
    if row not in _ROW_BY_LETTER or not 1 <= col <= SEATS_PER_ROW:
        return None
    return _ROW_BY_LETTER[row]["first_seat_no"] + col - 1


# --------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+()\-.\s]{7,20}$")


def _payload_dict(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TicketError("VALIDATION_ERROR", "Request body must be a JSON object.", 422)
    return payload


def _validate_name(payload: dict[str, Any], field: str = "name") -> str:
    value = payload.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise TicketError("VALIDATION_ERROR", "Passenger name is required.", 422, field=field)
    if not isinstance(value, str):
        raise TicketError("VALIDATION_ERROR", "Passenger name must be text.", 422, field=field)
    name = re.sub(r"\s+", " ", value.strip())
    if _CONTROL_RE.search(name):
        raise TicketError("VALIDATION_ERROR", "Passenger name contains invalid characters.", 422, field=field)
    if "<" in name or ">" in name:
        raise TicketError("VALIDATION_ERROR", "Passenger name contains characters that are not allowed.", 422, field=field)
    if len(name) < 2:
        raise TicketError("VALIDATION_ERROR", "Passenger name must be at least 2 characters.", 422, field=field)
    if len(name) > 60:
        raise TicketError("VALIDATION_ERROR", "Passenger name must be at most 60 characters.", 422, field=field)
    return name


def _validate_age(payload: dict[str, Any], field: str = "age") -> int:
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TicketError("VALIDATION_ERROR", "Age must be a whole number between 1 and 120.", 422, field=field)
    if not 1 <= value <= 120:
        raise TicketError("VALIDATION_ERROR", "Age must be between 1 and 120.", 422, field=field)
    return value


def _validate_email(payload: dict[str, Any], field: str = "email") -> str:
    value = payload.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise TicketError("VALIDATION_ERROR", "Email address is required.", 422, field=field)
    if not isinstance(value, str):
        raise TicketError("VALIDATION_ERROR", "Email address must be text.", 422, field=field)
    email = value.strip().lower()
    if _CONTROL_RE.search(value) or len(email) > 120 or not _EMAIL_RE.match(email):
        raise TicketError("VALIDATION_ERROR", "Enter a valid email address, e.g. you@example.com.", 422, field=field)
    return email


def _validate_phone(payload: dict[str, Any], field: str = "phone") -> str:
    value = payload.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TicketError("VALIDATION_ERROR", "Phone number must be text.", 422, field=field)
    phone = re.sub(r"\s+", " ", value.strip())
    if not phone:
        return ""
    if len(phone) > 20 or not _PHONE_RE.match(phone) or sum(ch.isdigit() for ch in phone) < 7:
        raise TicketError(
            "VALIDATION_ERROR",
            "Enter a valid phone number with at least 7 digits, or leave it blank.",
            422,
            field=field,
        )
    return phone


def _validate_promo(payload: dict[str, Any], field: str = "promo_code") -> tuple[str | None, int]:
    value = payload.get(field)
    if value is None:
        return None, 0
    if not isinstance(value, str):
        raise TicketError("VALIDATION_ERROR", "Promo code must be text.", 422, field=field)
    code = value.strip().upper()
    if not code:
        return None, 0
    if code not in PROMOS:
        raise TicketError("INVALID_PROMO", f"Promo code \"{code}\" is not valid.", 422, field=field)
    return code, PROMOS[code]


def _parse_int_param(value: Any, default: int, field: str, low: int, high: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise TicketError("VALIDATION_ERROR", f"{field} must be a whole number.", 422, field=field)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        number = int(value.strip())
    else:
        raise TicketError("VALIDATION_ERROR", f"{field} must be a whole number.", 422, field=field)
    if not low <= number <= high:
        raise TicketError("VALIDATION_ERROR", f"{field} must be between {low} and {high}.", 422, field=field)
    return number


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in exported CSV cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id       INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    age             INTEGER NOT NULL,
    email           TEXT NOT NULL,
    phone           TEXT NOT NULL DEFAULT '',
    seat_no         INTEGER NOT NULL CHECK (seat_no BETWEEN 1 AND 20),
    tier            TEXT NOT NULL,
    base_price      REAL NOT NULL,
    fee             REAL NOT NULL,
    discount        REAL NOT NULL DEFAULT 0,
    total_paid      REAL NOT NULL,
    promo_code      TEXT,
    status          TEXT NOT NULL CHECK (status IN ('confirmed', 'checked_in', 'cancelled')),
    waitlist_id     INTEGER,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    checked_in_at   TEXT,
    cancelled_at    TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_active_seat
    ON tickets (seat_no) WHERE status IN ('confirmed', 'checked_in');
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets (status);
CREATE INDEX IF NOT EXISTS idx_tickets_email ON tickets (email);

CREATE TABLE IF NOT EXISTS waitlist (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    name               TEXT NOT NULL,
    age                INTEGER NOT NULL,
    email              TEXT NOT NULL,
    phone              TEXT NOT NULL DEFAULT '',
    joined_at          TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('waiting', 'promoted', 'left')),
    promoted_ticket_id INTEGER,
    promoted_at        TEXT,
    left_at            TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_waitlist_active_email
    ON waitlist (email) WHERE status = 'waiting';
CREATE INDEX IF NOT EXISTS idx_waitlist_status ON waitlist (status);

CREATE TABLE IF NOT EXISTS cancelled_stack (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id     INTEGER NOT NULL,
    seat_no       INTEGER NOT NULL,
    refund_amount REAL NOT NULL,
    cancelled_at  TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    restored_at   TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_stack_active_ticket
    ON cancelled_stack (ticket_id) WHERE active = 1;
CREATE INDEX IF NOT EXISTS idx_stack_active ON cancelled_stack (active, id);

CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL DEFAULT 0,
    name       TEXT NOT NULL,
    seat_no    INTEGER NOT NULL DEFAULT 0,
    action     TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------


class TicketEngine:
    """Thread-safe ticketing engine backed by SQLite."""

    def __init__(self, db_path: str = "data/tickets.db") -> None:
        if db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(db_path))
            os.makedirs(parent, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.RLock()
        self.revision = 0
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 30000")
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.executescript(_SCHEMA)
        with self._conn:
            row = self._conn.execute("SELECT value FROM meta WHERE key = 'next_ticket_id'").fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('next_ticket_id', ?)",
                    (str(INITIAL_TICKET_ID),),
                )

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _bump(self) -> None:
        self.revision += 1

    # -- low level helpers -------------------------------------------------

    def _next_ticket_id(self) -> int:
        row = self._conn.execute("SELECT value FROM meta WHERE key = 'next_ticket_id'").fetchone()
        current = int(row["value"]) if row else INITIAL_TICKET_ID
        self._conn.execute(
            "INSERT INTO meta (key, value) VALUES ('next_ticket_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(current + 1),),
        )
        return current

    def _peek_next_ticket_id(self) -> int:
        row = self._conn.execute("SELECT value FROM meta WHERE key = 'next_ticket_id'").fetchone()
        return int(row["value"]) if row else INITIAL_TICKET_ID

    def _occupied_seats(self) -> set[int]:
        rows = self._conn.execute(
            "SELECT seat_no FROM tickets WHERE status IN ('confirmed', 'checked_in')"
        ).fetchall()
        return {int(row["seat_no"]) for row in rows}

    def _add_history(
        self,
        ticket_id: int,
        name: str,
        seat_no: int,
        action: str,
        detail: str,
        created_at: str | None = None,
    ) -> None:
        self._conn.execute(
            "INSERT INTO history (ticket_id, name, seat_no, action, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (ticket_id, name, seat_no, action, detail, created_at or utcnow()),
        )
        count = self._conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        if count > MAX_HISTORY:
            overflow = count - MAX_HISTORY
            self._conn.execute(
                "DELETE FROM history WHERE id IN "
                "(SELECT id FROM history ORDER BY id ASC LIMIT ?)",
                (overflow,),
            )

    def _price(self, tier: str, percent: int) -> tuple[float, float, float, float]:
        base = _TIER_BY_NAME[tier]["price"]
        fee = BOOKING_FEE
        discount = _clean(base * percent / 100.0) if percent else 0.0
        total = _clean(base - discount + fee)
        return float(base), float(fee), discount, total

    # -- serialisation -----------------------------------------------------

    def _ticket_dict(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        data = dict(row)
        info = seat_info(data["seat_no"])
        data["seat_label"] = info["seat_label"]
        data["seat_row"] = info["row"]
        data["seat_col"] = info["col"]
        data["seat_tier"] = info["tier"]
        for key in ("base_price", "fee", "discount", "total_paid"):
            data[key] = _money(data[key])
        data["promoted_from_waitlist"] = bool(data.get("waitlist_id"))
        return data

    def _history_dict(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        data = dict(row)
        data["seat_label"] = seat_label(data["seat_no"])
        return data

    def _waitlist_dict(self, row: sqlite3.Row | dict[str, Any], position: int | None = None) -> dict[str, Any]:
        data = dict(row)
        if position is not None:
            data["position"] = position
        return data

    # -- event -------------------------------------------------------------

    def event_info(self) -> dict[str, Any]:
        return public_event()

    # -- seat map ----------------------------------------------------------

    def list_seats(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ticket_id, seat_no, status FROM tickets "
                "WHERE status IN ('confirmed', 'checked_in')"
            ).fetchall()
            occupied = {int(row["seat_no"]): row for row in rows}
            seats: list[dict[str, Any]] = []
            confirmed = checked_in = 0
            for no in range(1, MAX_SEATS + 1):
                info = seat_info(no)
                row = occupied.get(no)
                is_occupied = row is not None
                if row is not None:
                    if row["status"] == STATUS_CHECKED_IN:
                        checked_in += 1
                    else:
                        confirmed += 1
                seats.append(
                    {
                        **info,
                        "status": "occupied" if is_occupied else "available",
                        "ticket_id": int(row["ticket_id"]) if row is not None else None,
                        "checked_in": bool(row is not None and row["status"] == STATUS_CHECKED_IN),
                    }
                )
            waiting = self._conn.execute(
                "SELECT COUNT(*) FROM waitlist WHERE status = 'waiting'"
            ).fetchone()[0]
            stack_depth = self._conn.execute(
                "SELECT COUNT(*) FROM cancelled_stack WHERE active = 1"
            ).fetchone()[0]
            occupied_count = confirmed + checked_in
            summary = {
                "total": MAX_SEATS,
                "occupied": occupied_count,
                "available": MAX_SEATS - occupied_count,
                "confirmed": confirmed,
                "checked_in": checked_in,
                "waitlist_count": waiting,
                "stack_depth": stack_depth,
                "next_ticket_id": self._peek_next_ticket_id(),
                "occupancy_percent": round(occupied_count / MAX_SEATS * 100, 1),
            }
            return {"seats": seats, "summary": summary, "revision": self.revision}

    # -- booking -----------------------------------------------------------

    def book(self, payload: Any) -> dict[str, Any]:
        data = _payload_dict(payload)
        name = _validate_name(data)
        age = _validate_age(data)
        email = _validate_email(data)
        phone = _validate_phone(data)
        promo_code, percent = _validate_promo(data)
        raw_seat = data.get("seat_no")
        requested_seat: int | None
        if raw_seat is None or raw_seat == "":
            requested_seat = None
        else:
            requested_seat = seat_info(raw_seat)["seat_no"]

        with self._lock, self._conn:
            occupied = self._occupied_seats()
            if requested_seat is not None:
                if requested_seat in occupied:
                    label = seat_label(requested_seat)
                    raise TicketError(
                        "SEAT_TAKEN",
                        f"Seat {label} was just taken. Please choose another seat.",
                        409,
                        field="seat_no",
                        seat_no=requested_seat,
                    )
                chosen = requested_seat
            else:
                chosen = next((no for no in range(1, MAX_SEATS + 1) if no not in occupied), -1)
                if chosen == -1:
                    raise TicketError(
                        "SOLD_OUT",
                        f"All {MAX_SEATS} seats are booked. Join the waiting list and we'll promote you automatically when a seat opens.",
                        409,
                    )

            info = seat_info(chosen)
            base, fee, discount, total = self._price(info["tier"], percent)
            ticket_id = self._next_ticket_id()
            now = utcnow()
            self._conn.execute(
                "INSERT INTO tickets (ticket_id, name, age, email, phone, seat_no, tier, base_price, fee, "
                "discount, total_paid, promo_code, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?)",
                (
                    ticket_id, name, age, email, phone, chosen, info["tier"], base, fee,
                    discount, total, promo_code, now, now,
                ),
            )
            detail = f"Seat {info['seat_label']} · {info['tier']} · ${total:.2f}"
            if promo_code:
                detail += f" · promo {promo_code}"
            self._add_history(ticket_id, name, chosen, "BOOKED", detail, now)
            self._bump()
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            ticket = self._ticket_dict(row)
            return {
                "ticket": ticket,
                "message": f"Booking confirmed — ticket #{ticket_id}, seat {info['seat_label']}.",
            }

    # -- tickets -----------------------------------------------------------

    def get_ticket(self, ticket_id: Any) -> dict[str, Any]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            return self._ticket_dict(row)

    def get_ticket_detail(self, ticket_id: Any) -> dict[str, Any]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            ticket = self._ticket_dict(row)
            history_rows = self._conn.execute(
                "SELECT * FROM history WHERE ticket_id = ? ORDER BY id ASC", (tid,)
            ).fetchall()
            stack_row = self._conn.execute(
                "SELECT * FROM cancelled_stack WHERE ticket_id = ? AND active = 1", (tid,)
            ).fetchone()
            stack_entry = None
            if stack_row is not None:
                depth = self._conn.execute(
                    "SELECT COUNT(*) FROM cancelled_stack WHERE active = 1"
                ).fetchone()[0]
                above = self._conn.execute(
                    "SELECT COUNT(*) FROM cancelled_stack WHERE active = 1 AND id > ?",
                    (stack_row["id"],),
                ).fetchone()[0]
                stack_entry = {
                    "stack_id": stack_row["id"],
                    "seat_no": stack_row["seat_no"],
                    "seat_label": seat_label(stack_row["seat_no"]),
                    "refund_amount": _money(stack_row["refund_amount"]),
                    "cancelled_at": stack_row["cancelled_at"],
                    "position_from_top": above + 1,
                    "depth": depth,
                    "is_top": above == 0,
                }
            waitlist_row = self._conn.execute(
                "SELECT * FROM waitlist WHERE promoted_ticket_id = ?", (tid,)
            ).fetchone()
            waitlist_entry = dict(waitlist_row) if waitlist_row is not None else None
            return {
                "ticket": ticket,
                "history": [self._history_dict(h) for h in history_rows],
                "in_stack": stack_entry is not None,
                "stack_entry": stack_entry,
                "waitlist_entry": waitlist_entry,
            }

    def search_tickets(
        self,
        q: Any = "",
        status: Any = "all",
        limit: Any = 100,
        offset: Any = 0,
    ) -> dict[str, Any]:
        if status is None or status == "":
            status = "all"
        if not isinstance(status, str) or status not in ("all", "active", "confirmed", "checked_in", "cancelled"):
            raise TicketError(
                "VALIDATION_ERROR",
                "status must be one of: all, active, confirmed, checked_in, cancelled.",
                422,
                field="status",
            )
        lim = _parse_int_param(limit, 100, "limit", 1, 500)
        off = _parse_int_param(offset, 0, "offset", 0, 10**9)
        query = "" if q is None else str(q).strip()
        if len(query) > 100:
            raise TicketError("VALIDATION_ERROR", "Search query must be at most 100 characters.", 422, field="q")

        where: list[str] = []
        params: list[Any] = []
        if status == "active":
            where.append("status IN ('confirmed', 'checked_in')")
        elif status != "all":
            where.append("status = ?")
            params.append(status)

        if query:
            like = _like_pattern(query)
            clauses = [
                "name LIKE ? ESCAPE '\\' COLLATE NOCASE",
                "email LIKE ? ESCAPE '\\' COLLATE NOCASE",
                "phone LIKE ? ESCAPE '\\' COLLATE NOCASE",
            ]
            params.extend([like, like, like])
            if re.fullmatch(r"#?\d+", query):
                number = int(query.lstrip("#"))
                clauses.append("ticket_id = ?")
                params.append(number)
                if 1 <= number <= MAX_SEATS:
                    clauses.append("seat_no = ?")
                    params.append(number)
            label_seat = seat_no_from_label(query)
            if label_seat is not None:
                clauses.append("seat_no = ?")
                params.append(label_seat)
            where.append("(" + " OR ".join(clauses) + ")")

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM tickets {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM tickets {where_sql} ORDER BY ticket_id DESC LIMIT ? OFFSET ?",
                (*params, lim, off),
            ).fetchall()
            return {
                "tickets": [self._ticket_dict(r) for r in rows],
                "total": total,
                "limit": lim,
                "offset": off,
                "query": query,
                "status": status,
            }

    # -- waitlist ----------------------------------------------------------

    def join_waitlist(self, payload: Any) -> dict[str, Any]:
        data = _payload_dict(payload)
        name = _validate_name(data)
        age = _validate_age(data)
        email = _validate_email(data)
        phone = _validate_phone(data)
        with self._lock, self._conn:
            waiting = self._conn.execute(
                "SELECT id, email FROM waitlist WHERE status = 'waiting' ORDER BY id ASC"
            ).fetchall()
            if len(waiting) >= MAX_WAITLIST:
                raise TicketError(
                    "WAITLIST_FULL",
                    f"The waiting list is full ({MAX_WAITLIST} passengers). Please try again later.",
                    409,
                )
            for index, row in enumerate(waiting):
                if row["email"] == email:
                    raise TicketError(
                        "ALREADY_WAITLISTED",
                        f"This email is already on the waiting list (position #{index + 1}).",
                        409,
                        field="email",
                        position=index + 1,
                        entry_id=row["id"],
                    )
            now = utcnow()
            cur = self._conn.execute(
                "INSERT INTO waitlist (name, age, email, phone, joined_at, status) "
                "VALUES (?, ?, ?, ?, ?, 'waiting')",
                (name, age, email, phone, now),
            )
            entry_id = int(cur.lastrowid)
            position = len(waiting) + 1
            self._add_history(0, name, 0, "WAITLISTED", f"Queue position #{position}", now)
            self._bump()
            row = self._conn.execute("SELECT * FROM waitlist WHERE id = ?", (entry_id,)).fetchone()
            entry = self._waitlist_dict(row, position)
            return {
                "entry": entry,
                "message": f"{name} joined the waiting list at position #{position}.",
            }

    def list_waitlist(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM waitlist WHERE status = 'waiting' ORDER BY id ASC"
            ).fetchall()
            entries = [self._waitlist_dict(row, i + 1) for i, row in enumerate(rows)]
            promoted_rows = self._conn.execute(
                "SELECT w.id, w.name, w.email, w.promoted_ticket_id, w.promoted_at, t.seat_no "
                "FROM waitlist w JOIN tickets t ON t.ticket_id = w.promoted_ticket_id "
                "WHERE w.status = 'promoted' ORDER BY w.promoted_at DESC, w.id DESC LIMIT 5"
            ).fetchall()
            recent_promoted = []
            for row in promoted_rows:
                item = dict(row)
                item["seat_label"] = seat_label(item["seat_no"])
                item["ticket_id"] = item["promoted_ticket_id"]
                recent_promoted.append(item)
            return {
                "capacity": MAX_WAITLIST,
                "count": len(entries),
                "entries": entries,
                "recent_promoted": recent_promoted,
            }

    def leave_waitlist(self, entry_id: Any) -> dict[str, Any]:
        wid = _parse_int_param(entry_id, -1, "entry_id", 1, 10**12)
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM waitlist WHERE id = ?", (wid,)).fetchone()
            if row is None:
                raise TicketError("WAITLIST_NOT_FOUND", "That waiting-list entry was not found.", 404)
            if row["status"] != "waiting":
                raise TicketError(
                    "NOT_WAITING",
                    f"{row['name']} is no longer on the waiting list.",
                    409,
                )
            position = self._conn.execute(
                "SELECT COUNT(*) FROM waitlist WHERE status = 'waiting' AND id <= ?", (wid,)
            ).fetchone()[0]
            now = utcnow()
            self._conn.execute(
                "UPDATE waitlist SET status = 'left', left_at = ? WHERE id = ?", (now, wid)
            )
            self._add_history(
                0, row["name"], 0, "LEFT_WAITLIST", f"Left waiting list from position #{position}", now
            )
            self._bump()
            updated = self._conn.execute("SELECT * FROM waitlist WHERE id = ?", (wid,)).fetchone()
            return {
                "entry": self._waitlist_dict(updated, position),
                "message": f"{row['name']} left the waiting list.",
            }

    # -- promotions (internal) ---------------------------------------------

    def _promote_next(self, seat_no: int, now: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM waitlist WHERE status = 'waiting' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        info = seat_info(seat_no)
        base, fee, discount, total = self._price(info["tier"], 0)
        ticket_id = self._next_ticket_id()
        self._conn.execute(
            "INSERT INTO tickets (ticket_id, name, age, email, phone, seat_no, tier, base_price, fee, "
            "discount, total_paid, promo_code, status, waitlist_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'confirmed', ?, ?, ?)",
            (
                ticket_id, row["name"], row["age"], row["email"], row["phone"], seat_no,
                info["tier"], base, fee, discount, total, row["id"], now, now,
            ),
        )
        self._conn.execute(
            "UPDATE waitlist SET status = 'promoted', promoted_at = ?, promoted_ticket_id = ? WHERE id = ?",
            (now, ticket_id, row["id"]),
        )
        self._add_history(
            ticket_id,
            row["name"],
            seat_no,
            "PROMOTED",
            f"Auto-promoted from waiting list to {info['seat_label']} · ${total:.2f}",
            now,
        )
        promoted = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        return self._ticket_dict(promoted)

    # -- cancellation & restore -------------------------------------------

    def cancel_ticket(self, ticket_id: Any) -> dict[str, Any]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            if row["status"] == STATUS_CHECKED_IN:
                raise TicketError(
                    "ALREADY_CHECKED_IN",
                    "This ticket has already been checked in and can no longer be cancelled.",
                    409,
                )
            if row["status"] == STATUS_CANCELLED:
                raise TicketError("ALREADY_CANCELLED", "This ticket is already cancelled.", 409)
            depth = self._conn.execute(
                "SELECT COUNT(*) FROM cancelled_stack WHERE active = 1"
            ).fetchone()[0]
            if depth >= MAX_STACK:
                raise TicketError(
                    "STACK_FULL",
                    f"The cancelled-ticket stack is full ({MAX_STACK}). Restore a ticket before cancelling another.",
                    409,
                )
            now = utcnow()
            seat_no = int(row["seat_no"])
            refund = _money(row["total_paid"])
            label = seat_label(seat_no)
            self._conn.execute(
                "UPDATE tickets SET status = 'cancelled', cancelled_at = ?, updated_at = ? WHERE ticket_id = ?",
                (now, now, tid),
            )
            self._conn.execute(
                "INSERT INTO cancelled_stack (ticket_id, seat_no, refund_amount, cancelled_at, active) "
                "VALUES (?, ?, ?, ?, 1)",
                (tid, seat_no, refund, now),
            )
            self._add_history(tid, row["name"], seat_no, "CANCELLED", f"Refund ${refund:.2f} · seat {label} released", now)
            promoted = self._promote_next(seat_no, now)
            self._bump()
            cancelled_row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            ticket = self._ticket_dict(cancelled_row)
            message = f"Ticket #{tid} cancelled. Refund of ${refund:.2f} issued."
            if promoted is not None:
                message += f" {promoted['name']} was auto-promoted to seat {promoted['seat_label']}."
            return {
                "ticket": ticket,
                "refund": refund,
                "promoted_ticket": promoted,
                "message": message,
            }

    def restore_ticket(self, ticket_id: Any) -> dict[str, Any]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            if row["status"] != STATUS_CANCELLED:
                raise TicketError("NOT_CANCELLED", f"Ticket #{tid} is not cancelled.", 409)
            stack_row = self._conn.execute(
                "SELECT * FROM cancelled_stack WHERE ticket_id = ? AND active = 1", (tid,)
            ).fetchone()
            if stack_row is None:
                raise TicketError("NOT_IN_STACK", f"Ticket #{tid} is not on the cancelled-ticket stack.", 409)
            occupied = self._occupied_seats()
            if len(occupied) >= MAX_SEATS:
                raise TicketError(
                    "NO_SEATS",
                    "No seats are available, so this ticket cannot be restored right now.",
                    409,
                )
            original_seat = int(row["seat_no"])
            if original_seat not in occupied:
                new_seat = original_seat
            else:
                # Prefer another free seat in the same tier before moving the
                # guest to a different (possibly much cheaper/pricier) section.
                original_tier = seat_info(original_seat)["tier"]
                new_seat = next(
                    (
                        no
                        for no in range(1, MAX_SEATS + 1)
                        if no not in occupied and seat_info(no)["tier"] == original_tier
                    ),
                    None,
                )
                if new_seat is None:
                    new_seat = next(no for no in range(1, MAX_SEATS + 1) if no not in occupied)
            now = utcnow()
            self._conn.execute(
                "UPDATE cancelled_stack SET active = 0, restored_at = ? WHERE id = ?",
                (now, stack_row["id"]),
            )
            self._conn.execute(
                "UPDATE tickets SET seat_no = ?, status = 'confirmed', cancelled_at = NULL, updated_at = ? "
                "WHERE ticket_id = ?",
                (new_seat, now, tid),
            )
            old_label = seat_label(original_seat)
            new_label = seat_label(new_seat)
            seat_changed = new_seat != original_seat
            if seat_changed:
                detail = (
                    f"Restored to {new_label} (original seat {old_label} was taken) · "
                    "refund reversed · original price honored"
                )
                message = (
                    f"Ticket #{tid} restored to seat {new_label} — original seat {old_label} was taken."
                )
            else:
                detail = f"Restored to {new_label} · refund of ${_money(row['total_paid']):.2f} reversed"
                message = f"Ticket #{tid} restored to seat {new_label}."
            self._add_history(tid, row["name"], new_seat, "RESTORED", detail, now)
            self._bump()
            restored_row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            return {
                "ticket": self._ticket_dict(restored_row),
                "seat_changed": seat_changed,
                "previous_seat_label": old_label,
                "previous_seat_no": original_seat,
                "in_stack": False,
                "message": message,
            }

    def list_stack(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.id AS stack_id, s.ticket_id, s.seat_no, s.refund_amount, s.cancelled_at, "
                "t.name, t.email, t.tier, t.total_paid "
                "FROM cancelled_stack s JOIN tickets t ON t.ticket_id = s.ticket_id "
                "WHERE s.active = 1 ORDER BY s.id DESC"
            ).fetchall()
            entries = []
            for index, row in enumerate(rows):
                item = dict(row)
                item["seat_label"] = seat_label(item["seat_no"])
                item["refund_amount"] = _money(item["refund_amount"])
                item["is_top"] = index == 0
                item["depth_position"] = index + 1
                entries.append(item)
            return {
                "capacity": MAX_STACK,
                "depth": len(entries),
                "entries": entries,
            }

    # -- check-in ----------------------------------------------------------

    def checkin_ticket(self, ticket_id: Any) -> dict[str, Any]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            if row["status"] == STATUS_CANCELLED:
                raise TicketError("TICKET_CANCELLED", "This ticket is cancelled and cannot be checked in.", 409)
            if row["status"] == STATUS_CHECKED_IN:
                raise TicketError(
                    "ALREADY_CHECKED_IN",
                    f"Ticket #{tid} has already been checked in.",
                    409,
                    checked_in_at=row["checked_in_at"],
                )
            now = utcnow()
            self._conn.execute(
                "UPDATE tickets SET status = 'checked_in', checked_in_at = ?, updated_at = ? WHERE ticket_id = ?",
                (now, now, tid),
            )
            label = seat_label(row["seat_no"])
            self._add_history(tid, row["name"], row["seat_no"], "CHECKED_IN", f"Checked in at door · seat {label}", now)
            self._bump()
            updated = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            return {
                "ticket": self._ticket_dict(updated),
                "message": f"Ticket #{tid} checked in — welcome, {row['name']}!",
            }

    # -- history -----------------------------------------------------------

    def list_history(
        self,
        action: Any = "all",
        q: Any = "",
        limit: Any = 500,
        offset: Any = 0,
    ) -> dict[str, Any]:
        if action is None or action == "":
            action = "all"
        if not isinstance(action, str) or (action != "all" and action not in HISTORY_ACTIONS):
            raise TicketError(
                "VALIDATION_ERROR",
                "action must be 'all' or one of: " + ", ".join(HISTORY_ACTIONS) + ".",
                422,
                field="action",
            )
        lim = _parse_int_param(limit, 500, "limit", 1, 500)
        off = _parse_int_param(offset, 0, "offset", 0, 10**9)
        query = "" if q is None else str(q).strip()
        if len(query) > 100:
            raise TicketError("VALIDATION_ERROR", "Search query must be at most 100 characters.", 422, field="q")

        where: list[str] = []
        params: list[Any] = []
        if action != "all":
            where.append("action = ?")
            params.append(action)
        if query:
            like = _like_pattern(query)
            clauses = [
                "name LIKE ? ESCAPE '\\' COLLATE NOCASE",
                "detail LIKE ? ESCAPE '\\' COLLATE NOCASE",
                "action LIKE ? ESCAPE '\\' COLLATE NOCASE",
            ]
            params.extend([like, like, like])
            if re.fullmatch(r"#?\d+", query):
                clauses.append("ticket_id = ?")
                params.append(int(query.lstrip("#")))
                seat_no_q = int(query.lstrip("#"))
                if 1 <= seat_no_q <= MAX_SEATS:
                    clauses.append("seat_no = ?")
                    params.append(seat_no_q)
            label_seat = seat_no_from_label(query)
            if label_seat is not None:
                clauses.append("seat_no = ?")
                params.append(label_seat)
            where.append("(" + " OR ".join(clauses) + ")")
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM history {where_sql}", params).fetchone()[0]
            total_all = self._conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM history {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, lim, off),
            ).fetchall()
            return {
                "entries": [self._history_dict(r) for r in rows],
                "total": total,
                "total_all": total_all,
                "capacity": MAX_HISTORY,
                "limit": lim,
                "offset": off,
                "action": action,
                "query": query,
            }

    # -- dashboard ---------------------------------------------------------

    def dashboard(self) -> dict[str, Any]:
        with self._lock:
            c = self._conn
            counts = {"confirmed": 0, "checked_in": 0, "cancelled": 0}
            for row in c.execute("SELECT status, COUNT(*) AS n FROM tickets GROUP BY status"):
                counts[row["status"]] = row["n"]
            confirmed = int(counts["confirmed"])
            checked_in = int(counts["checked_in"])
            cancelled = int(counts["cancelled"])
            occupied = confirmed + checked_in
            available = MAX_SEATS - occupied

            wait_counts = {"waiting": 0, "promoted": 0, "left": 0}
            for row in c.execute("SELECT status, COUNT(*) AS n FROM waitlist GROUP BY status"):
                wait_counts[row["status"]] = row["n"]
            stack_depth = int(
                c.execute("SELECT COUNT(*) FROM cancelled_stack WHERE active = 1").fetchone()[0]
            )
            next_id = self._peek_next_ticket_id()

            active_revenue = _money(
                c.execute(
                    "SELECT COALESCE(SUM(total_paid), 0) FROM tickets WHERE status IN ('confirmed', 'checked_in')"
                ).fetchone()[0]
            )
            refunded = _money(
                c.execute("SELECT COALESCE(SUM(total_paid), 0) FROM tickets WHERE status = 'cancelled'").fetchone()[0]
            )
            by_tier: dict[str, dict[str, Any]] = {
                tier["name"]: {"tickets": 0, "revenue": 0.0, "price": tier["price"], "color": tier["color"]}
                for tier in TIERS
            }
            for row in c.execute(
                "SELECT tier, COUNT(*) AS n, COALESCE(SUM(total_paid), 0) AS rev FROM tickets "
                "WHERE status IN ('confirmed', 'checked_in') GROUP BY tier"
            ):
                if row["tier"] in by_tier:
                    by_tier[row["tier"]]["tickets"] = int(row["n"])
                    by_tier[row["tier"]]["revenue"] = _money(row["rev"])

            hist_total = int(c.execute("SELECT COUNT(*) FROM history").fetchone()[0])
            by_action: dict[str, int] = {}
            for row in c.execute("SELECT action, COUNT(*) AS n FROM history GROUP BY action"):
                by_action[row["action"]] = int(row["n"])

            recent_checkin_rows = c.execute(
                "SELECT ticket_id, name, seat_no, checked_in_at FROM tickets "
                "WHERE status = 'checked_in' ORDER BY checked_in_at DESC, ticket_id DESC LIMIT 5"
            ).fetchall()
            recent_checkins = [
                {
                    "ticket_id": int(row["ticket_id"]),
                    "name": row["name"],
                    "seat_no": int(row["seat_no"]),
                    "seat_label": seat_label(int(row["seat_no"])),
                    "checked_in_at": row["checked_in_at"],
                }
                for row in recent_checkin_rows
            ]

            return {
                "generated_at": utcnow(),
                "revision": self.revision,
                "seats": {
                    "total": MAX_SEATS,
                    "confirmed": confirmed,
                    "checked_in": checked_in,
                    "occupied": occupied,
                    "available": available,
                    "occupancy_percent": round(occupied / MAX_SEATS * 100, 1),
                },
                "waitlist": {
                    "waiting": int(wait_counts["waiting"]),
                    "capacity": MAX_WAITLIST,
                    "promoted_total": int(wait_counts["promoted"]),
                    "left_total": int(wait_counts["left"]),
                    "percent_full": round(int(wait_counts["waiting"]) / MAX_WAITLIST * 100, 1),
                },
                "stack": {
                    "depth": stack_depth,
                    "capacity": MAX_STACK,
                    "percent_full": round(stack_depth / MAX_STACK * 100, 1),
                },
                "tickets": {
                    "issued_total": next_id - INITIAL_TICKET_ID,
                    "active_total": occupied,
                    "cancelled_current": cancelled,
                    "next_ticket_id": next_id,
                },
                "revenue": {
                    "active_revenue": active_revenue,
                    "refunded_amount": refunded,
                    "average_active_ticket": _money(active_revenue / occupied) if occupied else 0.0,
                    "by_tier": by_tier,
                },
                "activity": {
                    "total": hist_total,
                    "capacity": MAX_HISTORY,
                    "by_action": by_action,
                },
                "recent_checkins": recent_checkins,
            }

    # -- exports & calendar ------------------------------------------------

    def export_tickets_csv(self) -> str:
        columns = [
            "ticket_id", "name", "age", "email", "phone", "seat_no", "seat_label", "tier", "status",
            "base_price", "fee", "discount", "total_paid", "promo_code", "created_at", "updated_at",
            "checked_in_at", "cancelled_at",
        ]
        with self._lock:
            rows = [self._ticket_dict(r) for r in self._conn.execute(
                "SELECT * FROM tickets ORDER BY ticket_id ASC"
            ).fetchall()]
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_safe(row.get(col)) for col in columns])
        return buffer.getvalue()

    def export_history_csv(self) -> str:
        columns = ["id", "created_at", "action", "ticket_id", "name", "seat_no", "seat_label", "detail"]
        with self._lock:
            rows = [self._history_dict(r) for r in self._conn.execute(
                "SELECT * FROM history ORDER BY id ASC"
            ).fetchall()]
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_safe(row.get(col)) for col in columns])
        return buffer.getvalue()

    def calendar_ics(self, ticket_id: Any) -> tuple[str, str]:
        tid = _parse_int_param(ticket_id, -1, "ticket_id", 1, 10**12)
        with self._lock:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (tid,)).fetchone()
            if row is None:
                raise TicketError("TICKET_NOT_FOUND", f"Ticket #{tid} was not found.", 404)
            ticket = self._ticket_dict(row)
        if ticket["status"] == STATUS_CANCELLED:
            raise TicketError("TICKET_CANCELLED", "Cancelled tickets cannot be added to a calendar.", 409)

        def ics_escape(text: str) -> str:
            return (
                str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
                .replace("\n", "\\n")
            )

        def compact(iso: str) -> str:
            dt = datetime.fromisoformat(iso)
            return dt.strftime("%Y%m%dT%H%M%S")

        start = compact(EVENT["date"])
        # The show runs for 2.5 hours.
        from datetime import timedelta

        end_dt = datetime.fromisoformat(EVENT["date"]) + timedelta(hours=2, minutes=30)
        end = end_dt.strftime("%Y%m%dT%H%M%S")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        description = (
            f"Ticket #{ticket['ticket_id']} · Seat {ticket['seat_label']} ({ticket['tier']}) · "
            f"Attendee: {ticket['name']}. {EVENT['doors_label']}. Present this ticket (or ticket ID) at the door."
        )
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Bookmarkd//Ticket Booking//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:ticket-{ticket['ticket_id']}@bookmarkd.boxoffice",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            f"SUMMARY:{ics_escape(EVENT['title'] + ' — ' + EVENT['tagline'].split(' · ')[0])}",
            f"LOCATION:{ics_escape(EVENT['venue'] + ', ' + EVENT['city'])}",
            f"DESCRIPTION:{ics_escape(description)}",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
        return "\r\n".join(lines) + "\r\n", f"kaleido-ticket-{tid}.ics"

    # -- reset -------------------------------------------------------------

    def reset(self, confirm: Any = None) -> dict[str, Any]:
        if confirm != "RESET":
            raise TicketError(
                "RESET_NOT_CONFIRMED",
                'Type "RESET" to confirm clearing all box-office data.',
                422,
                field="confirm",
            )
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM tickets")
            self._conn.execute("DELETE FROM waitlist")
            self._conn.execute("DELETE FROM cancelled_stack")
            self._conn.execute("DELETE FROM history")
            self._conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('waitlist', 'cancelled_stack', 'history')"
            )
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES ('next_ticket_id', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(INITIAL_TICKET_ID),),
            )
            self._bump()
            return {
                "message": "Box office reset. All bookings, waitlist entries, cancelled tickets and history were cleared.",
                "revision": self.revision,
            }
