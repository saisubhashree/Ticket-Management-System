# Bookmark'd — Ticket Booking Management System

**From a 20-seat C console program to a live, persistent web box office.**

### ▶ [Open the live app →](https://saisubhashree.github.io/Ticket-Management-System/)

Bookmark'd keeps the soul of the original project — 20 seats, a FIFO waiting list of 15, a LIFO stack of cancelled tickets, a 500-entry history, and ticket IDs starting at `#1001` — and turns it into a real ticket booking web app.

It has an interactive seat map, tiered pricing and promo codes, printable e-tickets with a barcode and calendar invite, real-time multi-tab sync, a door check-in desk, box-office analytics and CSV exports — all on a SQLite database with **zero third-party dependencies** (Python standard library + vanilla JS/CSS).

![Bookmark'd booking page](docs/screenshots/book.png)

## Live demo (GitHub Pages)

**Live URL:** https://saisubhashree.github.io/Ticket-Management-System/

The GitHub Pages deployment runs the complete interface entirely in the browser. `static/js/local-backend.js` implements the same REST contract as `app.py`, stores data in each visitor's `localStorage`, seeds a realistic demo show on first visit and syncs open tabs over `BroadcastChannel`. Calendar invites and CSV exports are generated in the browser too. Because this static demo keeps data per browser, use **Dashboard → Reset box office** to clear it.

For a shared, multi-user box office, run the Python server below — the same frontend automatically talks to its REST + SSE API instead. To rebuild the Pages bundle after changing anything in `static/`, run `make pages` and commit the updated `docs/` folder.

## Quick start

**Requirements:** Python 3.10 or newer (tested on 3.14). Nothing to install — no pip, npm or build step. The UI uses self-hosted Inter and JetBrains Mono fonts, licensed under the SIL Open Font License (license files live in `static/fonts/`).

```bash
git clone https://github.com/saisubhashree/Ticket-Management-System.git
cd Ticket-Management-System
python3 app.py
```

Open **http://127.0.0.1:8000**. Press `Ctrl+C` to stop.

| Command | What it does |
|---|---|
| `python3 app.py` | Start the box office on port 8000 with `data/tickets.db` |
| `python3 app.py --port 9000 --reset` | Use another port and start from a clean slate |
| `python3 app.py --host 0.0.0.0 --db /path/tickets.db` | Expose on your network / choose the database file |
| `python3 scripts/seed_demo.py --reset` | Fill a running box office with a realistic demo night |
| `make test` | Run the 49 unit + HTTP integration tests |
| `make stress` | Run the concurrent stress + load test and regenerate `STRESS_TEST_REPORT.md` |
| `make pages` | Rebuild the GitHub Pages live demo from `static/` into `docs/` |
| `make legacy` | Rebuild the original C console program (`ticket_system`) |

> Want to see it populated right away? Start the server, then in another terminal run `python3 scripts/seed_demo.py --reset` and refresh the page.

## What makes it stand out

- **Interactive stage-shaped seat map** — 20 seats in rows A–D across three price tiers, hover tooltips, keyboard-accessible buttons, one-click auto-assign, and live availability. Clicking an occupied seat on the dashboard's seat array jumps into the ticket or pre-selects an available seat.
- **A real ticket, not just a row** — every booking becomes a ticket stub with a generated barcode, `Add to calendar` (`.ics`), print-optimised layout, and a full chronological journey (booked → promoted → cancelled → restored → checked in).
- **Race-safe booking** — concurrent requests for the same seat resolve to one winner with a clean `409 SEAT_TAKEN`; a partial unique SQLite index is the last line of defence against double-booking.
- **Live across tabs** — Server-Sent Events push every booking, cancellation, promotion and check-in to other open tabs instantly, with a “Live update” toast and no refresh needed.
- **FIFO waiting list with a circular-queue visual** — a 15-slot ring shows the queue filling from the front; the first person is auto-promoted into a newly freed seat and receives a new ticket automatically.
- **LIFO restore stack** — a 20-slot stack meter and highlighted “Next to restore” card make the original data structure visible. Restoring reverses the refund, reuses the original seat when free, otherwise picks the next free seat in the same tier (and finally any free seat), honouring the original price.
- **Door check-in desk** — staff can type a ticket ID (`1001`) or a seat label (`A3`). The result panel distinguishes valid entry, already checked in, cancelled and not found.
- **Live box-office dashboard** — revenue, occupancy donut, revenue-by-tier bars, a clickable 20-cell seat array (a nod to the original C `seatOccupied[]` array), recent check-ins and one-click CSV exports.
- **Thoughtful booking flow** — tiered prices, promo codes (`NEON10`, `ENCORE20`), transparent fee breakdown, live price preview, validation with inline errors, and instant confirmation.
- **Searchable audit trail** — filter/search 500 retained operations by action, name, ticket ID, seat or detail; every entry links back to its ticket.
- **Professional presentation** — a calm, light, minimalist interface, self-hosted Inter and JetBrains Mono, responsive down to 320 px, reduced-motion support, print styles, security headers and full keyboard/ARIA support.

## Design language

Bookmark'd uses a **light, minimal interface built for clarity and speed**:

- **Calm surfaces** — white cards on a soft neutral canvas, hairline borders, generous whitespace and one clear blue accent. Tier colors and status badges use quiet pastel tints only where they carry meaning.
- **Readable typography** — Inter for all copy and headings, JetBrains Mono only for ticket IDs, references and numeric details. No uppercase display type, gradients, glow effects or decorative patterns.
- **Functional visuals** — the seat map, circular waitlist ring, stack depth meter, occupancy donut, tier revenue bars and 20-seat array stay as simple, legible data views that make the box office easy to operate.
- **Efficient and accessible** — keyboard-friendly controls with visible focus states, reduced-motion support, layouts from 320 px to desktop, clean black-and-white printed tickets, and no non-essential animation.

## Screenshots

| My Tickets | Waitlist (FIFO circular queue) |
|---|---|
| ![My tickets](docs/screenshots/tickets.png) | ![Waiting list with circular queue ring](docs/screenshots/waitlist.png) |

| Cancelled tickets (LIFO stack) | Box-office dashboard |
|---|---|
| ![Restore stack](docs/screenshots/restore.png) | ![Dashboard](docs/screenshots/dashboard.png) |

| Ticket details | Mobile booking |
|---|---|
| ![Ticket detail modal](docs/screenshots/ticket.png) | <img src="docs/screenshots/mobile-booking.png" alt="Mobile booking view" width="320"> |

## How to use

1. **Book Tickets** — pick any available seat on the map, or leave it on *Auto-assign* and the next best free seat is chosen for you. Enter name, age, email and optional phone, apply a promo code if you have one, and confirm. You immediately get an e-ticket with print and calendar options.
2. **My Tickets** — search by ticket ID, name, email, phone or seat label, filter by status, open any ticket to see its journey, print it, add it to a calendar, check it in, cancel it, or restore it.
3. **Waitlist** — when the house is full (or whenever you want to hold a place), join the line. Positions are first-come, first-served. When a ticket is cancelled, the passenger at the front is promoted automatically into a new ticket for the freed seat. You can leave the queue at any time.
4. **Restore** — cancelled tickets land on a stack (newest on top). Restoring a ticket reverses its refund and reinstates the booking. If the original seat is gone, Bookmark'd assigns the next free seat in the same tier first; if all 20 seats are sold, restore waits until a seat opens.
5. **Activity** — the audit trail of the latest 500 operations, searchable and filterable by action, with CSV exports.
6. **Dashboard** — live KPIs, occupancy and tier revenue charts, the 20-seat array, door check-in, CSV exports, and a typed-confirmation box-office reset.

### Limits, pricing & rules

| Rule | Value |
|---|---|
| Event | **KALEIDO — Live in Concert · World Tour 2027**, Aurora Arena · Main Hall |
| Seats | 20 seats, rows A–D × 5 (`A1`–`D5`) |
| Tiers | Row A **VIP $149** · Row B **Premium $99** · Rows C–D **Standard $59** |
| Booking fee | $3.50 per ticket (not discounted) |
| Promo codes | `NEON10` (10% off ticket price) · `ENCORE20` (20% off) |
| Ticket IDs | Start at `#1001`, increase by one per issued ticket (including promotions) |
| Waiting list | 15 passengers, FIFO, one waiting entry per email |
| Restore stack | 20 cancelled tickets, LIFO order, any stack entry can be restored |
| History | Latest 500 operations; oldest rows are trimmed automatically |
| Cancellation | Free before check-in; full refund; seat released; first waiter auto-promoted |
| Check-in | Confirmed tickets only; checked-in tickets cannot be cancelled or restored |
| Restore rules | Reverses the refund; original seat if free → same-tier free seat → any free seat; price honoured |
| Persistence | SQLite in WAL mode (`data/tickets.db` by default); survives restart |

Event details, prices, promos and fees live in the configuration block at the top of `ticket_core.py`.

## Architecture

```
 Browser (single-page app: vanilla JS + CSS + self-hosted fonts, no build step)
     │  REST/JSON  +  Server-Sent Events (/api/stream)
     ▼
 app.py — ThreadingHTTPServer
     │  routing · request size limits · JSON errors · security headers
     │  static file serving · SSE broadcaster
     ▼
 ticket_core.py — TicketEngine
     │  validation · pricing · FIFO promotion · LIFO restore · history cap
     │  analytics · CSV export · ICS calendar generation
     ▼
 SQLite (WAL) — data/tickets.db
        tickets · waitlist · cancelled_stack · history · meta
```

The engine serialises mutations with a re-entrant lock around SQLite transactions. The schema adds partial unique indexes as hard guarantees:

- `idx_tickets_active_seat` — a seat can have at most one active (`confirmed` / `checked_in`) ticket.
- `idx_waitlist_active_email` — one waiting-list entry per email while waiting.
- `idx_stack_active_ticket` — a ticket can sit on the active restore stack at most once.

### From C data structures to the web

| Original C concept | Web implementation |
|---|---|
| `confirmedTickets[20]` + `seatOccupied[21]` array | `tickets` table with seat uniqueness; live seat map and the dashboard's 20-cell seat array |
| Circular queue `waitlist[15]` (front/rear) | `waitlist` table ordered by insertion id (FIFO), capacity 15, unique waiting email; visualised as a 15-slot ring |
| Stack `cancelledStack[20]` (LIFO) | `cancelled_stack` table of active entries ordered newest-first; visualised as a 20-slot depth meter; any entry restorable |
| `history[500]` ring buffer | `history` table trimmed to the latest 500 rows in the same transaction as each new entry |
| `nextTicketId = 1001` global | `meta.next_ticket_id` counter, persisted across restarts and reset cleanly |
| Menu actions 1–8 | REST API + SPA views: Book, My Tickets, Waitlist, Restore, Activity, Dashboard, plus check-in, exports and calendars |

### Project structure

```
.
├── app.py                  # HTTP server, API routes, SSE, static files
├── ticket_core.py          # Domain engine, validation, persistence, exports
├── static/
│   ├── index.html          # App shell
│   ├── css/styles.css      # Design system
│   ├── js/app.js           # SPA logic (routing, seat map, modals, live updates)
│   ├── js/local-backend.js # Browser-side backend used by the GitHub Pages demo
│   ├── fonts/              # Self-hosted Inter, JetBrains Mono
│   └── favicon.svg
├── scripts/
│   ├── seed_demo.py        # Optional demo-data seeder over the HTTP API
│   └── build_pages.py      # Builds the static GitHub Pages demo into docs/
├── tests/
│   ├── test_engine.py      # 28 domain/unit/concurrency tests
│   ├── test_api.py         # 21 HTTP integration tests
│   └── stress_test.py      # Concurrent stress + load harness → report
├── docs/                   # GitHub Pages site (index.html + static/) and README screenshots
├── STRESS_TEST_REPORT.md   # Latest generated stress-test report
├── Makefile                # run / test / stress / demo / pages / legacy shortcuts
├── ticketsystem.c          # Original C console program (reference)
├── ticket_system           # Compiled original C binary
└── README.md
```

### REST API

All JSON responses use the error shape `{"error": {"code": "...", "message": "...", "field": "..."}}`. Successful mutations broadcast an SSE `update` event containing the originating tab's `X-Client-Id` so other tabs refresh and show a toast.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Minimal liveness probe → `{"status":"ok"}` (excluded from access logs) |
| `GET` | `/api/health` | Service status, revision, SSE subscriber count |
| `GET` | `/api/event` | Event info, tiers, promo codes, limits, fee |
| `GET` | `/api/seats` | Seat map + summary (occupied/available/waitlist/stack) |
| `POST` | `/api/tickets` | Book a ticket (`name`, `age`, `email`, `phone?`, `seat_no?`, `promo_code?`) |
| `GET` | `/api/tickets?q=&status=&limit=&offset=` | Search/list tickets; `status`: `all`, `active`, `confirmed`, `checked_in`, `cancelled` |
| `GET` | `/api/tickets/{id}` | Ticket detail + history journey + stack/waitlist context |
| `POST` | `/api/tickets/{id}/cancel` | Cancel, refund, push to stack, auto-promote FIFO waiter |
| `POST` | `/api/tickets/{id}/restore` | Restore from the stack (reverses refund) |
| `POST` | `/api/tickets/{id}/checkin` | Door check-in |
| `GET` | `/api/tickets/{id}/calendar.ics` | Download calendar invite (confirmed/checked-in only) |
| `POST` | `/api/waitlist` | Join the FIFO waiting list |
| `GET` | `/api/waitlist` | Waiting queue + recently promoted |
| `DELETE` | `/api/waitlist/{id}` | Leave the waiting list |
| `GET` | `/api/stack` | Active cancelled-ticket stack, newest first |
| `GET` | `/api/history?action=&q=&limit=&offset=` | Audit trail, newest first |
| `GET` | `/api/dashboard` | KPIs, tier revenue, seat/queue/stack counts, recent check-ins |
| `GET` | `/api/export/tickets.csv` | CSV export of all tickets |
| `GET` | `/api/export/history.csv` | CSV export of the retained history |
| `POST` | `/api/admin/reset` | Reset everything (`{"confirm": "RESET"}`) |
| `GET` | `/api/stream` | SSE stream (`hello`, `update` events, 15 s heartbeat) |

Status codes used: `200`, `201`, `400`, `404`, `405`, `409`, `413`, `422`, `500`. Request bodies are capped at 64 KB and must be valid JSON objects. HTML responses send a strict Content-Security-Policy; API responses are `no-store`.

## Testing & stress results

```bash
python3 -m unittest discover -s tests -v   # 49 tests, a couple of seconds
python3 tests/stress_test.py               # spawns a private server + temp DB
```

The unit/API suite covers seat allocation, tier pricing and promos, every validation and conflict path, FIFO promotion, stack capacity/LIFO/arbitrary restore, same-tier restore fallback, no-seat restores, check-in rules, the 500-row history cap, search/filter/pagination, CSV/ICS exports (including formula-injection escaping), persistence across restarts, reset semantics, concurrent booking/seat races, HTTP error shapes, path traversal, oversized/chunked bodies, security headers, SSE delivery, the `/health` liveness probe, `/health` access-log suppression and silent idle-client timeouts.

The stress harness (`tests/stress_test.py`) spawned its own server against a temporary SQLite database and passed **all eight scenarios** in about **6 seconds** (full output in [STRESS_TEST_REPORT.md](STRESS_TEST_REPORT.md)):

| Scenario | What happened | Result |
|---|---|---|
| API fuzzing & validation | 50 malformed, hostile, oversized and invalid requests → deliberate 4xx responses, zero 5xx; data intact | PASS |
| Concurrent booking rush | 160 simultaneous bookings (80 fighting over seat A1) → exactly **20** winners, **140** clean 409s, all 20 seats unique, IDs 1001–1020 | PASS |
| Waitlist capacity & duplicate race | 70 concurrent joins (50 unique + 20 duplicate variants) → exactly **15** waiting, unique emails, FIFO positions 1–15 | PASS |
| History saturation | 466 join/leave operations → log capped at exactly **500**, newest retained, oldest trimmed | PASS |
| Concurrent churn storm | 8 workers × 30 iterations of cancel/restore/check-in/book/join/leave → zero 5xx, all errors expected domain conflicts, **every seat/queue/stack/history/revenue invariant** held, SQLite `integrity_check` = ok | PASS |
| SSE fan-out | 5 persistent subscribers → **5/5** received the live broadcast | PASS |
| Read load test | 3,000 mixed reads over 32 keep-alive workers in 3.99 s → **≈752 req/s**, p50 42.0 ms, p95 44.8 ms, p99 47.2 ms, zero errors | PASS |
| Final integrity audit | API state + direct SQLite file agree on seats, tickets, stack, queue, history, revenue and refunds | PASS |

Numbers depend on the machine; run `make stress` to regenerate the report on yours.

## Original C console program

The original project lives alongside the web app as a reference implementation — same 20-seat / 15-waitlist / 500-history limits, now over a real database in the web version.

```bash
make legacy                 # or: gcc ticketsystem.c -o ticket_system
./ticket_system
```

## Notes & limitations

- This is a single-event box office. Event details, tiers and promos are configurable in `ticket_core.py`.
- Checkout and refunds are simulated; no real payment processor is connected. Demo promo codes are intentionally visible in the UI.
- There is no login: the app is designed as a single box-office terminal shared by staff. Add authentication before exposing it publicly.
- No emails are sent; promoted waitlist passengers receive a new ticket in the system (visible under My Tickets and by ticket ID/search).
- The printed barcode is decorative artwork derived from the ticket ID; door staff enter the ticket ID or seat label.
- Database data lives in `data/tickets.db` (gitignored). Use **Dashboard → Reset box office** (type `RESET`) or `python3 app.py --reset` to start fresh.
