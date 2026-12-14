#!/usr/bin/env python3
"""Bookmark'd — Ticket Booking web application server.

Zero-dependency Python standard library HTTP server that serves the single-page
frontend in ``static/`` and a JSON API backed by :mod:`ticket_core` (SQLite).

Run:
    python3 app.py                 # http://127.0.0.1:8000
    python3 app.py --port 9000 --db data/tickets.db
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import signal
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ticket_core import EVENT, TicketEngine, TicketError, utcnow

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MAX_BODY_BYTES = 64 * 1024
HEARTBEAT_SECONDS = 15

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

HTML_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class ApiError(Exception):
    """Transport-level API error (bad JSON, unknown route, ...)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --------------------------------------------------------------------------
# Server-sent events fan-out
# --------------------------------------------------------------------------


class Broadcaster:
    """Fan out state-change notifications to every connected SSE client."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue] = set()
        self._closed = False

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._lock:
            if not self._closed:
                self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)

    @staticmethod
    def _offer(q: queue.Queue, item) -> None:
        try:
            q.put_nowait(item)
        except queue.Full:
            # Slow client: drop the oldest pending notification, keep the newest.
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            try:
                q.put_nowait(item)
            except queue.Full:
                pass

    def publish(self, payload: dict) -> None:
        with self._lock:
            if self._closed:
                return
            subscribers = list(self._subscribers)
        for q in subscribers:
            self._offer(q, payload)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            subscribers = list(self._subscribers)
            self._subscribers.clear()
        for q in subscribers:
            self._offer(q, None)


# --------------------------------------------------------------------------
# Routing table
# --------------------------------------------------------------------------

API_ROUTES: list[tuple[str, re.Pattern, str]] = [
    ("GET", re.compile(r"^/health$"), "health"),
    ("GET", re.compile(r"^/api/health$"), "api_health"),
    ("GET", re.compile(r"^/api/event$"), "api_event"),
    ("GET", re.compile(r"^/api/seats$"), "api_seats"),
    ("GET", re.compile(r"^/api/dashboard$"), "api_dashboard"),
    ("GET", re.compile(r"^/api/waitlist$"), "api_waitlist_list"),
    ("GET", re.compile(r"^/api/stack$"), "api_stack_list"),
    ("GET", re.compile(r"^/api/history$"), "api_history"),
    ("GET", re.compile(r"^/api/tickets$"), "api_tickets_search"),
    ("GET", re.compile(r"^/api/tickets/(?P<id>\d+)$"), "api_ticket_detail"),
    ("GET", re.compile(r"^/api/tickets/(?P<id>\d+)/calendar\.ics$"), "api_ticket_ics"),
    ("GET", re.compile(r"^/api/export/tickets\.csv$"), "api_export_tickets"),
    ("GET", re.compile(r"^/api/export/history\.csv$"), "api_export_history"),
    ("GET", re.compile(r"^/api/stream$"), "api_stream"),
    ("POST", re.compile(r"^/api/tickets$"), "api_book"),
    ("POST", re.compile(r"^/api/waitlist$"), "api_waitlist_join"),
    ("POST", re.compile(r"^/api/tickets/(?P<id>\d+)/cancel$"), "api_cancel"),
    ("POST", re.compile(r"^/api/tickets/(?P<id>\d+)/restore$"), "api_restore"),
    ("POST", re.compile(r"^/api/tickets/(?P<id>\d+)/checkin$"), "api_checkin"),
    ("POST", re.compile(r"^/api/admin/reset$"), "api_reset"),
    ("DELETE", re.compile(r"^/api/waitlist/(?P<id>\d+)$"), "api_waitlist_leave"),
]

METHOD_ORDER = ["GET", "POST", "DELETE"]


def _q(query: dict[str, list[str]], key: str, default=None):
    values = query.get(key)
    if not values:
        return default
    return values[0]


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------


class TicketHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    block_on_close = False
    request_queue_size = 256

    def __init__(
        self,
        server_address: tuple[str, int],
        engine: TicketEngine,
        broadcaster: Broadcaster | None = None,
        static_dir: Path = STATIC_DIR,
        quiet: bool = True,
    ) -> None:
        self.engine = engine
        self.broadcaster = broadcaster or Broadcaster()
        self.static_dir = Path(static_dir).resolve()
        self.quiet = quiet
        self.started_at = time.time()
        super().__init__(server_address, TicketHandler)

    def handle_error(self, request, client_address) -> None:
        # Idle keep-alive clients and abrupt disconnects are routine; do not
        # dump noisy tracebacks for them. Real errors still get reported.
        exc = sys.exc_info()[1]
        if isinstance(exc, (TimeoutError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class TicketHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Bookmarkd/1.0"
    sys_version = ""
    timeout = 30

    # -- logging -----------------------------------------------------------

    def _is_health_path(self) -> bool:
        return urlsplit(getattr(self, "path", "") or "").path == "/health"

    def log_message(self, fmt: str, *args) -> None:
        # Health probes are high-frequency and not interesting in access logs.
        if self._is_health_path():
            return
        if not getattr(self.server, "quiet", True):
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def log_error(self, fmt: str, *args) -> None:
        message = fmt % args if args else str(fmt)
        lowered = message.lower()
        # Idle keep-alive timeouts are benign; BaseHTTPRequestHandler logs them
        # via log_error(). Silence those instead of cluttering the terminal.
        if "timed out" in lowered or "timeout" in lowered:
            return
        self.log_message("%s", message)

    def version_string(self) -> str:
        return self.server_version

    # -- response helpers --------------------------------------------------

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        headers: dict[str, str] | None = None,
        cache_control: str = "no-store",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", HTML_CSP)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _json(self, status: int, payload: dict, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", headers)

    def _json_error(self, status: int, error: dict, headers: dict[str, str] | None = None) -> None:
        self._json(status, {"error": error}, headers)

    def _plain(self, status: int, text: str) -> None:
        self._send_bytes(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    # -- request entry points ---------------------------------------------

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_PUT(self) -> None:
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        self._method_not_allowed()

    def do_OPTIONS(self) -> None:
        self._method_not_allowed()

    def do_HEAD(self) -> None:
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        path = urlsplit(self.path).path
        if path.startswith("/api/") or path == "/health":
            allow = "GET" if path == "/health" else "GET, POST, DELETE"
            self._json_error(
                405,
                {
                    "code": "METHOD_NOT_ALLOWED",
                    "message": f"Method {self.command} is not allowed for this endpoint.",
                },
                {"Allow": allow},
            )
        else:
            self._plain(405, "Method Not Allowed")

    def _dispatch(self, method: str) -> None:
        try:
            parsed = urlsplit(self.path)
            path = unquote(parsed.path)
            if path.startswith("/api/") or path == "/health":
                query = parse_qs(parsed.query, keep_blank_values=True)
                self._handle_api(method, path, query)
            elif method == "GET":
                self._serve_static(path)
            else:
                self._plain(405, "Method Not Allowed")
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            # Idle clients and early disconnects are not server errors.
            self.close_connection = True
        except Exception:  # pragma: no cover - last-resort safety net
            traceback.print_exc(file=sys.stderr)
            self.close_connection = True
            try:
                self._json_error(500, {"code": "INTERNAL_ERROR", "message": "Unexpected server error."})
            except Exception:
                self.close_connection = True

    # -- API ---------------------------------------------------------------

    def _handle_api(self, method: str, path: str, query: dict[str, list[str]]) -> None:
        matched_path = False
        allowed: list[str] = []
        for route_method, pattern, handler_name in API_ROUTES:
            match = pattern.match(path)
            if not match:
                continue
            matched_path = True
            if route_method != method:
                allowed.append(route_method)
                continue
            try:
                getattr(self, handler_name)(match.groupdict(), query)
            except TicketError as exc:
                self._json_error(exc.status, exc.to_dict())
            except ApiError as exc:
                self._json_error(exc.status, {"code": exc.code, "message": exc.message})
            except (TimeoutError, BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except Exception:
                traceback.print_exc(file=sys.stderr)
                try:
                    self._json_error(
                        500,
                        {"code": "INTERNAL_ERROR", "message": "Something went wrong on our end. Please try again."},
                    )
                except Exception:
                    self.close_connection = True
            return
        if matched_path:
            allowed_sorted = sorted(set(allowed), key=lambda m: METHOD_ORDER.index(m) if m in METHOD_ORDER else 99)
            self._json_error(
                405,
                {
                    "code": "METHOD_NOT_ALLOWED",
                    "message": f"Method {method} is not allowed for this endpoint.",
                },
                {"Allow": ", ".join(allowed_sorted)},
            )
        else:
            self._json_error(404, {"code": "NOT_FOUND", "message": "API endpoint not found."})

    def _read_json(self) -> dict:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise ApiError(400, "BAD_REQUEST", "Chunked request bodies are not supported.")
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self.close_connection = True
            raise ApiError(400, "BAD_REQUEST", "Invalid Content-Length header.")
        if length < 0:
            self.close_connection = True
            raise ApiError(400, "BAD_REQUEST", "Invalid Content-Length header.")
        if length > MAX_BODY_BYTES:
            # Do not read an oversized body: close the connection instead.
            self.close_connection = True
            raise ApiError(
                413,
                "PAYLOAD_TOO_LARGE",
                f"Request body is too large (maximum {MAX_BODY_BYTES // 1024} KB).",
            )
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if len(raw) < length:
            self.close_connection = True
            raise ApiError(400, "BAD_REQUEST", "Incomplete request body.")
        if not raw.strip():
            return {}
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ApiError(400, "INVALID_JSON", "Request body must be UTF-8 encoded JSON.")

        def _reject_constant(value: str):
            raise ValueError(value)

        try:
            data = json.loads(text, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError):
            raise ApiError(400, "INVALID_JSON", "Request body must be valid JSON.")
        if not isinstance(data, dict):
            raise ApiError(400, "INVALID_JSON", "Request body must be a JSON object.")
        return data

    def _broadcast(self, action: str, message: str, **extra) -> None:
        payload = {
            "revision": self.server.engine.revision,
            "action": action,
            "message": message,
            "client_id": self.headers.get("X-Client-Id", ""),
            "at": utcnow(),
        }
        payload.update(extra)
        self.server.broadcaster.publish(payload)

    # -- API handlers: reads -------------------------------------------------

    def health(self, groups: dict, query: dict) -> None:
        self._json(200, {"status": "ok"})

    def api_health(self, groups: dict, query: dict) -> None:
        self._json(
            200,
            {
                "status": "ok",
                "service": "bookmarkd",
                "time": utcnow(),
                "uptime_seconds": round(time.time() - self.server.started_at, 2),
                "revision": self.server.engine.revision,
                "sse_clients": self.server.broadcaster.count,
            },
        )

    def api_event(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.event_info())

    def api_seats(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.list_seats())

    def api_dashboard(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.dashboard())

    def api_waitlist_list(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.list_waitlist())

    def api_stack_list(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.list_stack())

    def api_history(self, groups: dict, query: dict) -> None:
        self._json(
            200,
            self.server.engine.list_history(
                action=_q(query, "action", "all"),
                q=_q(query, "q", ""),
                limit=_q(query, "limit"),
                offset=_q(query, "offset", 0),
            ),
        )

    def api_tickets_search(self, groups: dict, query: dict) -> None:
        self._json(
            200,
            self.server.engine.search_tickets(
                q=_q(query, "q", ""),
                status=_q(query, "status", "all"),
                limit=_q(query, "limit"),
                offset=_q(query, "offset", 0),
            ),
        )

    def api_ticket_detail(self, groups: dict, query: dict) -> None:
        self._json(200, self.server.engine.get_ticket_detail(int(groups["id"])))

    def api_ticket_ics(self, groups: dict, query: dict) -> None:
        text, filename = self.server.engine.calendar_ics(int(groups["id"]))
        self._send_bytes(
            200,
            text.encode("utf-8"),
            "text/calendar; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def api_export_tickets(self, groups: dict, query: dict) -> None:
        csv_text = self.server.engine.export_tickets_csv()
        self._send_bytes(
            200,
            csv_text.encode("utf-8"),
            "text/csv; charset=utf-8",
            {"Content-Disposition": 'attachment; filename="bookmarkd-tickets.csv"'},
        )

    def api_export_history(self, groups: dict, query: dict) -> None:
        csv_text = self.server.engine.export_history_csv()
        self._send_bytes(
            200,
            csv_text.encode("utf-8"),
            "text/csv; charset=utf-8",
            {"Content-Disposition": 'attachment; filename="bookmarkd-activity-history.csv"'},
        )

    # -- API handlers: writes ------------------------------------------------

    def api_book(self, groups: dict, query: dict) -> None:
        data = self._read_json()
        result = self.server.engine.book(data)
        ticket = result["ticket"]
        self._broadcast(
            "ticket.booked",
            f"Seat {ticket['seat_label']} ({ticket['tier']}) was just booked.",
            ticket_id=ticket["ticket_id"],
            seat_no=ticket["seat_no"],
        )
        self._json(201, result)

    def api_waitlist_join(self, groups: dict, query: dict) -> None:
        data = self._read_json()
        result = self.server.engine.join_waitlist(data)
        entry = result["entry"]
        self._broadcast(
            "waitlist.joined",
            f"{entry['name']} joined the waiting list at position #{entry['position']}.",
            waitlist_id=entry["id"],
        )
        self._json(201, result)

    def api_waitlist_leave(self, groups: dict, query: dict) -> None:
        self._read_json()
        result = self.server.engine.leave_waitlist(int(groups["id"]))
        self._broadcast(
            "waitlist.left",
            result["message"],
            waitlist_id=result["entry"]["id"],
        )
        self._json(200, result)

    def api_cancel(self, groups: dict, query: dict) -> None:
        self._read_json()
        result = self.server.engine.cancel_ticket(int(groups["id"]))
        promoted = result.get("promoted_ticket")
        self._broadcast(
            "ticket.cancelled",
            result["message"],
            ticket_id=result["ticket"]["ticket_id"],
            seat_no=result["ticket"]["seat_no"],
            promoted_ticket_id=promoted["ticket_id"] if promoted else None,
        )
        self._json(200, result)

    def api_restore(self, groups: dict, query: dict) -> None:
        self._read_json()
        result = self.server.engine.restore_ticket(int(groups["id"]))
        self._broadcast(
            "ticket.restored",
            result["message"],
            ticket_id=result["ticket"]["ticket_id"],
            seat_no=result["ticket"]["seat_no"],
        )
        self._json(200, result)

    def api_checkin(self, groups: dict, query: dict) -> None:
        self._read_json()
        result = self.server.engine.checkin_ticket(int(groups["id"]))
        self._broadcast(
            "ticket.checked_in",
            result["message"],
            ticket_id=result["ticket"]["ticket_id"],
            seat_no=result["ticket"]["seat_no"],
        )
        self._json(200, result)

    def api_reset(self, groups: dict, query: dict) -> None:
        data = self._read_json()
        result = self.server.engine.reset(data.get("confirm"))
        self._broadcast("boxoffice.reset", result["message"])
        self._json(200, result)

    # -- API handlers: server-sent events -------------------------------------

    def _sse_send(self, event: str, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self.wfile.write(f"event: {event}\ndata: {data}\n\n".encode("utf-8"))
        self.wfile.flush()

    def api_stream(self, groups: dict, query: dict) -> None:
        broadcaster: Broadcaster = self.server.broadcaster
        subscriber = broadcaster.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            for key, value in SECURITY_HEADERS.items():
                self.send_header(key, value)
            self.end_headers()
            self.close_connection = True
            self.wfile.write(b"retry: 2500\n\n")
            self._sse_send("hello", {"revision": self.server.engine.revision, "time": utcnow()})
            while True:
                try:
                    payload = subscriber.get(timeout=HEARTBEAT_SECONDS)
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    continue
                if payload is None:
                    break
                self._sse_send("update", payload)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            broadcaster.unsubscribe(subscriber)

    # -- static files --------------------------------------------------------

    def _serve_static(self, path: str) -> None:
        static_dir: Path = self.server.static_dir
        if path in ("/", "/index.html"):
            target = static_dir / "index.html"
        elif path == "/favicon.ico":
            target = static_dir / "favicon.svg"
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
            if not rel or rel.endswith("/") or "\x00" in rel:
                self._plain(404, "Not Found")
                return
            try:
                target = (static_dir / rel).resolve()
                if not target.is_relative_to(static_dir):
                    self._plain(404, "Not Found")
                    return
            except (OSError, ValueError):
                self._plain(404, "Not Found")
                return
        else:
            self._plain(404, "Not Found")
            return

        if not target.is_file():
            self._plain(404, "Not Found")
            return
        try:
            body = target.read_bytes()
        except OSError:
            self._plain(404, "Not Found")
            return
        content_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        cache = "public, max-age=86400" if target.suffix.lower() == ".woff2" else "no-cache"
        self._send_bytes(200, body, content_type, cache_control=cache)


# --------------------------------------------------------------------------
# Factory and CLI
# --------------------------------------------------------------------------


def create_server(
    engine: TicketEngine,
    broadcaster: Broadcaster | None = None,
    host: str = "127.0.0.1",
    port: int = 8000,
    static_dir: Path = STATIC_DIR,
    quiet: bool = True,
) -> TicketHTTPServer:
    return TicketHTTPServer((host, port), engine, broadcaster, static_dir, quiet)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bookmark'd ticket booking web app")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="Interface to bind (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")), help="Port to listen on (default 8000)")
    parser.add_argument(
        "--db",
        default=os.environ.get("TICKET_DB", str(BASE_DIR / "data" / "tickets.db")),
        help="SQLite database path (default data/tickets.db)",
    )
    parser.add_argument("--quiet", action="store_true", help="Disable request logging")
    parser.add_argument("--reset", action="store_true", help="Clear all existing data on startup")
    args = parser.parse_args(argv)

    engine = TicketEngine(args.db)
    if args.reset:
        engine.reset("RESET")
    broadcaster = Broadcaster()
    try:
        server = create_server(engine, broadcaster, args.host, args.port, quiet=args.quiet)
    except OSError as exc:
        print(f"Could not start server on {args.host}:{args.port}: {exc}", file=sys.stderr)
        engine.close()
        return 1

    actual_host, actual_port = server.server_address[:2]
    display_host = "localhost" if actual_host in ("0.0.0.0", "127.0.0.1", "::") else actual_host
    print("")
    print("  ▸ Bookmark'd Box Office is live")
    print(f"    URL   : http://{display_host}:{actual_port}")
    print(f"    Event : {EVENT['title']} — {EVENT['tagline']}")
    print(f"    DB    : {os.path.abspath(args.db)}")
    if args.reset:
        print("    Data  : reset on startup")
    print("    Press Ctrl+C to stop.\n")
    sys.stdout.flush()

    def _handle_term(signum, frame):  # pragma: no cover - signal path
        threading.Thread(target=server.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGTERM, _handle_term)
    except (ValueError, OSError):
        pass

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nShutting down Bookmark'd…")
    finally:
        broadcaster.close()
        server.server_close()
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
