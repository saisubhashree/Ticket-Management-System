#!/usr/bin/env python3
"""Populate a running Bookmark'd box office with a small, realistic demo night.

Usage:
    python3 scripts/seed_demo.py --reset
    python3 scripts/seed_demo.py --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class SeedError(Exception):
    pass


def call(base_url: str, method: str, path: str, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        base_url + path,
        method=method,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
            message = parsed.get("error", {}).get("message", detail)
        except json.JSONDecodeError:
            message = detail
        raise SeedError(f"{method} {path} → HTTP {exc.code}: {message}") from None
    except urllib.error.URLError as exc:
        raise SeedError(f"Cannot reach {base_url}: {exc.reason}") from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Seed the Bookmark'd demo box office over its HTTP API")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--reset", action="store_true", help="Clear all existing data first")
    args = parser.parse_args(argv)
    base_url = args.base_url.rstrip("/")
    parsed = urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        parser.error("--base-url must be an http(s) URL")

    print(f"Seeding demo data into {base_url} …")
    if args.reset:
        status, _ = call(base_url, "POST", "/api/admin/reset", {"confirm": "RESET"})
        if status != 200:
            raise SeedError(f"reset failed with HTTP {status}")
        print("  · box office reset")

    tickets = {}
    people = [
        ("Maya Chen", 29, "maya.chen@example.com", "+1 555 010 2030", 1, "NEON10"),
        ("Leo Park", 34, "leo.park@example.com", "", 2, None),
        ("Aria Singh", 26, "aria.singh@example.com", "+1 555 010 2032", 3, "ENCORE20"),
        ("Noah Williams", 27, "noah.w@example.com", "", 4, None),
        ("Zoe Kim", 28, "zoe.kim@example.com", "", 5, "NEON10"),
        ("Omar Hassan", 31, "o.hassan@example.com", "+1 555 010 2035", 6, None),
        ("Lily Chen", 24, "lily.chen@example.com", "", 7, None),
        ("Ethan Brooks", 36, "ethan.b@example.com", "", 8, None),
        ("Priya Nair", 29, "priya.nair@example.com", "+1 555 010 2038", 9, "NEON10"),
        ("Diego Alvarez", 33, "diego.a@example.com", "", 10, None),
        ("Sofia Rossi", 25, "sofia.rossi@example.com", "", 11, None),
    ]
    for name, age, email, phone, seat_no, promo in people:
        _, result = call(
            base_url,
            "POST",
            "/api/tickets",
            {
                "name": name,
                "age": age,
                "email": email,
                "phone": phone,
                "seat_no": seat_no,
                "promo_code": promo,
            },
        )
        tickets[name] = result["ticket"]
    print(f"  · booked {len(tickets)} tickets")

    waiters = [
        ("Nina Patel", 30, "nina.patel@example.com", "+1 555 020 1001"),
        ("Theo Martin", 41, "theo.martin@example.com", ""),
        ("Amara Okafor", 27, "amara.o@example.com", "+1 555 020 1003"),
        ("Jonas Weber", 38, "jonas.weber@example.com", ""),
        ("Hana Sato", 23, "hana.sato@example.com", "+1 555 020 1005"),
        ("Ravi Menon", 35, "ravi.menon@example.com", ""),
        ("Elena Petrova", 32, "elena.p@example.com", ""),
    ]
    for name, age, email, phone in waiters:
        call(
            base_url,
            "POST",
            "/api/waitlist",
            {"name": name, "age": age, "email": email, "phone": phone},
        )
    print(f"  · added {len(waiters)} waiting-list passengers")

    for name in ("Leo Park", "Omar Hassan"):
        call(base_url, "POST", f"/api/tickets/{tickets[name]['ticket_id']}/checkin")
    print("  · checked in 2 guests at the door")

    for name in ("Noah Williams", "Sofia Rossi"):
        _, result = call(base_url, "POST", f"/api/tickets/{tickets[name]['ticket_id']}/cancel")
        print(f"  · cancelled {name}: {result['message']}")

    print("Demo data ready. Open the box office and explore!")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SeedError as exc:
        print(f"\nSeed failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
