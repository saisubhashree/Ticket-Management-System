# Bookmark'd — Stress Test Report

Generated: 2026-12-14T19:34:08+00:00

## Environment

| Item | Value |
|---|---|
| Platform | `Linux-7.0.0-48-generic-x86_64-with-glibc2.43` |
| Python | `3.14.4` |
| Cpu Count | `16` |
| Server | `spawned · http://127.0.0.1:54375 (pid 316911)` |
| Database | `/tmp/bookmarkd-stress-k432hn7e/stress.db` |
| Total test time | 5.64s |
| Harness | `tests/stress_test.py` |

## Summary

| # | Scenario | Requests | Duration | 2xx | 4xx | 5xx | Transport errors | Result |
|---:|---|---:|---:|---:|---:|---:|---:|---|
| 1 | API fuzzing & validation | 50 | 0.02s | 16 | 34 | 0 | 0 | PASS |
| 2 | Concurrent booking rush | 163 | 0.05s | 23 | 140 | 0 | 0 | PASS |
| 3 | Waitlist capacity & duplicate race | 86 | 0.03s | 31 | 55 | 0 | 0 | PASS |
| 4 | History saturation | 467 | 0.17s | 467 | 0 | 0 | 0 | PASS |
| 5 | Concurrent churn storm | 209 | 0.45s | 125 | 84 | 0 | 0 | PASS |
| 6 | Real-time SSE fan-out | 2 | 0.56s | 1 | 1 | 0 | 0 | PASS |
| 7 | Read load test | 3000 | 3.97s | 3000 | 0 | 0 | 0 | PASS |
| 8 | Final integrity invariants | 6 | 0.01s | 6 | 0 | 0 | 0 | PASS |

**Overall: PASS — all checks passed.**

## Scenario details

### 1. API fuzzing & validation — PASS

Malformed JSON, hostile strings, invalid payloads, forbidden methods, traversal attempts and oversized bodies must never produce a 5xx or corrupt data.

- Requests: **50** in **0.02s** (2134.0 req/s)
- Status distribution: `{'200': 15, '201': 1, '400': 5, '404': 4, '405': 3, '422': 22}`
- Expected domain errors: `{'INVALID_JSON': 5, 'VALIDATION_ERROR': 21, 'NOT_FOUND': 2, 'METHOD_NOT_ALLOWED': 3, 'INVALID_PROMO': 1}`
- Latency: min 0.2 ms · mean 0.4 ms · p50 0.4 ms · p95 0.7 ms · p99 1.0 ms · max 1.1 ms
- ✓ no 5xx from fuzzing
- ✓ no transport failures from fuzzing
- ✓ fuzzing gets deliberate HTTP statuses
- ✓ valid booking still succeeds after fuzzing
- ✓ SQL injection did not corrupt the schema
- ✓ exactly one seat sold during fuzzing

### 2. Concurrent booking rush — PASS

160 simultaneous bookings compete for 20 seats (half explicitly fight for seat A1); a seat must never be sold twice.

- Requests: **163** in **0.05s** (3110.6 req/s)
- Status distribution: `{'200': 3, '201': 20, '409': 140}`
- Expected domain errors: `{'SEAT_TAKEN': 79, 'SOLD_OUT': 61}`
- Latency: min 0.5 ms · mean 8.4 ms · p50 9.2 ms · p95 11.5 ms · p99 11.7 ms · max 12.0 ms
- ✓ exactly 20 bookings succeed — got 20
- ✓ no 5xx under booking contention
- ✓ no transport failures
- ✓ every rejected booking is a clean 409 — 409
- ✓ exactly one specific-seat booking wins
- ✓ rejection codes are SEAT_TAKEN or SOLD_OUT — {'SEAT_TAKEN': 79, 'SOLD_OUT': 61}
- ✓ all 20 seats are now occupied
- ✓ no seats remain
- ✓ booked seats are exactly 1..20
- ✓ no duplicate seats in the database
- ✓ ticket ids are unique
- ✓ next ticket id advanced to 1021
- ✓ revenue equals 20 active tickets
- ✓ dashboard revenue matches booked tickets — 1900.0 vs 1900.0
- ✓ tier counts are 5 VIP / 5 Premium / 10 Standard
- ✓ booking latency p99 under 1s
- Note: 80 requests fought over seat A1, 80 requested auto-assignment; 20 winners, 140 clean 409s; burst took 0.05s.

### 3. Waitlist capacity & duplicate race — PASS

70 concurrent joins (50 unique + 20 duplicate variants) against a full house; the FIFO queue must stop at exactly 15 unique waiting entries.

- Requests: **86** in **0.03s** (3103.0 req/s)
- Status distribution: `{'200': 16, '201': 15, '409': 55}`
- Expected domain errors: `{'ALREADY_WAITLISTED': 2, 'WAITLIST_FULL': 53}`
- Latency: min 0.3 ms · mean 5.9 ms · p50 6.6 ms · p95 10.0 ms · p99 10.3 ms · max 10.6 ms
- ✓ exactly 15 waitlist joins succeed
- ✓ no 5xx during waitlist rush
- ✓ no transport failures
- ✓ rejections are capacity or duplicate errors — {'ALREADY_WAITLISTED': 2, 'WAITLIST_FULL': 53}
- ✓ waitlist is exactly full
- ✓ waitlist emails are unique
- ✓ queue positions are FIFO 1..15
- ✓ queue ids are strictly increasing
- ✓ all waitlist entries can leave
- ✓ waitlist is empty after draining
- Note: 50 unique + 20 duplicate join attempts in 0.02s; capacity held at 15, rejections: {'ALREADY_WAITLISTED': 2, 'WAITLIST_FULL': 53}.

### 4. History saturation — PASS

Join/leave cycles push the audit log past its 500-row cap; the oldest records are trimmed while the newest records remain queryable.

- Requests: **467** in **0.17s** (2727.1 req/s)
- Status distribution: `{'200': 234, '201': 233}`
- Latency: min 0.3 ms · mean 0.3 ms · p50 0.3 ms · p95 0.4 ms · p99 0.5 ms · max 1.7 ms
- ✓ history cycling operations all succeed
- ✓ history is capped at 500
- ✓ history response returns 500 rows
- ✓ newest history row is retained
- ✓ oldest history row was trimmed — oldest id=17
- ✓ waitlist is empty again
- Note: Started at 50 records, ran 466 operations to force trimming; history stayed at exactly 500.

### 5. Concurrent churn storm — PASS

8 workers × 30 iterations of cancellations, restores, check-ins, bookings and waitlist changes, followed by full invariant checks.

- Requests: **209** in **0.45s** (462.6 req/s)
- Status distribution: `{'200': 84, '201': 41, '409': 84}`
- Expected domain errors: `{'NO_SEATS': 21, 'SOLD_OUT': 43, 'NOT_WAITING': 7, 'STACK_FULL': 1, 'ALREADY_CHECKED_IN': 4, 'ALREADY_CANCELLED': 4, 'TICKET_CANCELLED': 2, 'SEAT_TAKEN': 2}`
- Latency: min 0.3 ms · mean 2.7 ms · p50 2.9 ms · p95 3.4 ms · p99 3.6 ms · max 3.9 ms
- ✓ prelude leaves waiting entries to exercise leave
- ✓ prelude finds a free seat after draining waitlist
- ✓ churn prelude operations succeed
- ✓ churn prelude exercised join
- ✓ churn prelude exercised cancel
- ✓ churn prelude exercised leave
- ✓ churn prelude exercised checkin
- ✓ churn prelude exercised book
- ✓ churn prelude exercised restore
- ✓ no write request returned 5xx — Counter({409: 84, 200: 69, 201: 36})
- ✓ no transport errors under churn
- ✓ no read errors under churn — 0
- ✓ all domain errors are expected — set()
- ✓ all operation families succeed at least once — {'join': 30, 'cancel': 30, 'leave': 18, 'checkin': 20, 'book': 11, 'restore': 10}
- ✓ seats endpoint — HTTP 200 
- ✓ dashboard endpoint — HTTP 200 
- ✓ tickets endpoint — HTTP 200 
- ✓ stack endpoint — HTTP 200 
- ✓ waitlist endpoint — HTTP 200 
- ✓ history endpoint — HTTP 200 
- ✓ 20 seats are returned
- ✓ seat labels are A1..D5
- ✓ seat states are consistent — confirmed=0 checked_in=20 occupied=20 available=0
- ✓ active ticket count matches seats
- ✓ no seat is double-booked
- ✓ ticket ids are unique
- ✓ every occupied seat belongs to an active ticket
- ✓ occupied seats reference their ticket
- ✓ stack depth is within capacity
- ✓ stack depth equals cancelled tickets
- ✓ every stack entry maps to a cancelled ticket
- ✓ waitlist is within capacity and unique — count=3
- ✓ waitlist positions are sequential
- ✓ history stays within 500 records — records=500
- ✓ history page size matches total
- ✓ history is ordered newest first
- ✓ dashboard counts match the seat map
- ✓ dashboard queue/stack counts match
- ✓ ticket issue counter is coherent — issued=40 tickets=40 next=1041
- ✓ revenue matches active tickets — dashboard=1940.0 expected=1940.0
- ✓ refunds match cancelled tickets — dashboard=1420.0 expected=1420.0
- ✓ SQLite integrity check passes — ok
- ✓ SQLite ticket count matches API
- ✓ SQLite active seat count matches
- ✓ SQLite has no duplicate active seats
- ✓ SQLite waitlist count matches
- ✓ SQLite stack count matches
- ✓ SQLite history count matches
- Note: 8 workers × 30 iterations in 0.43s. writes: {'restore': 30, 'book': 55, 'leave': 37, 'cancel': 52, 'join': 26, 'checkin': 40}, successes: {'join': 30, 'cancel': 30, 'leave': 18, 'checkin': 20, 'book': 11, 'restore': 10}, reads: 0 errors.

### 6. Real-time SSE fan-out — PASS

Five EventSource-style subscribers wait for a live mutation; every subscriber must receive the broadcast.

- Requests: **2** in **0.56s** (3.6 req/s)
- Status distribution: `{'200': 1, '409': 1}`
- Expected domain errors: `{'NO_SEATS': 1}`
- Latency: min 0.7 ms · mean 0.9 ms · p50 0.9 ms · p95 1.1 ms · p99 1.1 ms · max 1.1 ms
- ✓ all SSE clients complete their handshake
- ✓ an update-triggering action succeeds — HTTP 200 
- ✓ every SSE client receives the update — 5/5
- ✓ SSE client 1 received valid JSON
- ✓ SSE client 2 received valid JSON
- ✓ SSE client 3 received valid JSON
- ✓ SSE client 4 received valid JSON
- ✓ SSE client 5 received valid JSON
- Note: 5 persistent EventSource clients received the update within one broadcast.

### 7. Read load test — PASS

3000 mixed read requests over 32 keep-alive connections; reports throughput and p50/p95/p99 latency.

- Requests: **3000** in **3.97s** (755.9 req/s)
- Status distribution: `{'200': 3000}`
- Latency: min 0.8 ms · mean 41.9 ms · p50 42.0 ms · p95 44.4 ms · p99 50.0 ms · max 52.9 ms
- ✓ all load-test requests return 200 — Counter({200: 3000})
- ✓ no transport errors during load
- ✓ no 5xx during load
- ✓ throughput is useful (>100 req/s) — 757 req/s
- ✓ p95 read latency under 500ms — 44.4 ms
- Note: 3000 read requests across 32 keep-alive workers in 3.97s — 757 req/s; latency p50 42.0 ms, p95 44.4 ms, p99 50.0 ms, max 52.9 ms.

### 8. Final integrity invariants — PASS

A final independent audit of seats, tickets, waitlist, restore stack, history, revenue and the SQLite file.

- Requests: **6** in **0.01s** (784.7 req/s)
- Status distribution: `{'200': 6}`
- Latency: min 0.5 ms · mean 1.0 ms · p50 0.9 ms · p95 1.5 ms · p99 1.6 ms · max 1.6 ms
- ✓ seats endpoint — HTTP 200 
- ✓ dashboard endpoint — HTTP 200 
- ✓ tickets endpoint — HTTP 200 
- ✓ stack endpoint — HTTP 200 
- ✓ waitlist endpoint — HTTP 200 
- ✓ history endpoint — HTTP 200 
- ✓ 20 seats are returned
- ✓ seat labels are A1..D5
- ✓ seat states are consistent — confirmed=0 checked_in=20 occupied=20 available=0
- ✓ active ticket count matches seats
- ✓ no seat is double-booked
- ✓ ticket ids are unique
- ✓ every occupied seat belongs to an active ticket
- ✓ occupied seats reference their ticket
- ✓ stack depth is within capacity
- ✓ stack depth equals cancelled tickets
- ✓ every stack entry maps to a cancelled ticket
- ✓ waitlist is within capacity and unique — count=2
- ✓ waitlist positions are sequential
- ✓ history stays within 500 records — records=500
- ✓ history page size matches total
- ✓ history is ordered newest first
- ✓ dashboard counts match the seat map
- ✓ dashboard queue/stack counts match
- ✓ ticket issue counter is coherent — issued=40 tickets=40 next=1041
- ✓ revenue matches active tickets — dashboard=1940.0 expected=1940.0
- ✓ refunds match cancelled tickets — dashboard=1420.0 expected=1420.0
- ✓ SQLite integrity check passes — ok
- ✓ SQLite ticket count matches API
- ✓ SQLite active seat count matches
- ✓ SQLite has no duplicate active seats
- ✓ SQLite waitlist count matches
- ✓ SQLite stack count matches
- ✓ SQLite history count matches

## Load test latency

| Metric | Value |
|---|---|
| MIN | 0.8 ms |
| MEAN | 41.9 ms |
| P50 | 42.0 ms |
| P95 | 44.4 ms |
| P99 | 50.0 ms |
| MAX | 52.9 ms |
| Throughput | 757 req/s |

## Final state snapshot

| Metric | Value |
|---|---|
| Occupied | 20 |
| Available | 0 |
| Checked In | 20 |
| Waitlist | 2 |
| Stack | 20 |
| History | 500 |
| Issued | 40 |
| Revenue | $1,940.00 |
| Refunded | $1,420.00 |

## Notes

- The server serialises mutations with a re-entrant lock around SQLite transactions; a partial unique index `idx_tickets_active_seat` is the final guard against double-booking.
- The history table is trimmed to the newest 500 rows inside the same write transaction that creates the new record.
- Waitlist joins are capacity-checked and email-unique while waiting; promotions are FIFO and happen inside the cancellation transaction.
- Restores prefer the original seat, then a free seat in the same tier, then any free seat; the original price is honoured.
- These tests use simulated payments; no real payment provider or email delivery is involved.
