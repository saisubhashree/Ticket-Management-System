/*
 * Bookmark'd — browser-side backend for the GitHub Pages live demo.
 *
 * Implements the same REST contract as app.py + ticket_core.py, but keeps all
 * data in localStorage so the SPA runs as a fully functional static site.
 * Cross-tab updates are relayed through BroadcastChannel (with a storage-event
 * fallback), and CSV/ICS downloads are generated in the browser.
 */
(function (root) {
  'use strict';

  // ------------------------------------------------------------------------
  // Configuration (mirrors ticket_core.py)
  // ------------------------------------------------------------------------

  const MAX_SEATS = 20;
  const MAX_WAITLIST = 15;
  const MAX_HISTORY = 500;
  const MAX_STACK = 20;
  const INITIAL_TICKET_ID = 1001;
  const BOOKING_FEE = 3.5;
  const SEATS_PER_ROW = 5;
  const STORAGE_KEY = 'bookmarkd:state:v1';
  const EVENT_KEY = 'bookmarkd:event';
  const LIVE_CHANNEL = 'bookmarkd-live';

  const EVENT = {
    brand: "Bookmark'd",
    title: 'KALEIDO',
    tagline: 'Live in Concert · World Tour 2027',
    venue: 'Aurora Arena · Main Hall',
    city: 'San Francisco, CA',
    date: '2027-06-19T19:30:00',
    doors: '2027-06-19T18:30:00',
    date_label: 'Saturday, June 19, 2027 · 7:30 PM',
    doors_label: 'Doors open at 6:30 PM',
    currency: 'USD',
    currency_symbol: '$',
    fee_per_ticket: BOOKING_FEE,
    genre: 'Live music · One night only',
  };

  const TIERS = [
    { name: 'VIP', price: 149.0, rows: ['A'], perk: 'Front row · early entry + tour poster', color: '#fbbf24' },
    { name: 'Premium', price: 99.0, rows: ['B'], perk: 'Priority floor access', color: '#c084fc' },
    { name: 'Standard', price: 59.0, rows: ['C', 'D'], perk: 'Reserved seating', color: '#22d3ee' },
  ];

  const ROWS = [
    { row: 'A', tier: 'VIP', price: 149.0, seats: 5, first_seat_no: 1 },
    { row: 'B', tier: 'Premium', price: 99.0, seats: 5, first_seat_no: 6 },
    { row: 'C', tier: 'Standard', price: 59.0, seats: 5, first_seat_no: 11 },
    { row: 'D', tier: 'Standard', price: 59.0, seats: 5, first_seat_no: 16 },
  ];

  const PROMOS = { NEON10: 10, ENCORE20: 20 };
  const HISTORY_ACTIONS = ['BOOKED', 'WAITLISTED', 'PROMOTED', 'CANCELLED', 'RESTORED', 'CHECKED_IN', 'LEFT_WAITLIST'];
  const ACTIVE = ['confirmed', 'checked_in'];
  const TIER_BY_NAME = Object.fromEntries(TIERS.map((tier) => [tier.name, tier]));
  const ROW_BY_LETTER = Object.fromEntries(ROWS.map((row) => [row.row, row]));

  // ------------------------------------------------------------------------
  // Errors & helpers
  // ------------------------------------------------------------------------

  function localError(code, message, status, details) {
    const err = new Error(message);
    err.code = code;
    err.status = status || 400;
    err.details = details || {};
    return err;
  }

  function validationError(message, field) {
    return localError('VALIDATION_ERROR', message, 422, { field });
  }

  function utcnow() {
    return new Date().toISOString();
  }

  function roundMoney(value) {
    return Math.round((Number(value || 0) + Number.EPSILON) * 100) / 100;
  }

  function round1(value) {
    return Math.round(Number(value) * 10) / 10;
  }

  function moneyText(value) {
    return `$${Number(value || 0).toFixed(2)}`;
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function publicEvent() {
    return {
      ...EVENT,
      tiers: TIERS.map((tier) => ({ ...tier })),
      rows: ROWS.map((row) => ({ ...row })),
      promos: Object.entries(PROMOS).map(([code, percent]) => ({
        code,
        percent,
        label: `${percent}% off`,
      })),
      limits: {
        seats: MAX_SEATS,
        waitlist: MAX_WAITLIST,
        history: MAX_HISTORY,
        stack: MAX_STACK,
        initial_ticket_id: INITIAL_TICKET_ID,
        seats_per_row: SEATS_PER_ROW,
      },
    };
  }

  function seatInfo(seatNo) {
    if (typeof seatNo !== 'number' || !Number.isInteger(seatNo) || seatNo < 1 || seatNo > MAX_SEATS) {
      throw validationError(`Seat number must be a whole number between 1 and ${MAX_SEATS}.`, 'seat_no');
    }
    const rowIndex = Math.floor((seatNo - 1) / SEATS_PER_ROW);
    const col = ((seatNo - 1) % SEATS_PER_ROW) + 1;
    const row = ROWS[rowIndex];
    return {
      seat_no: seatNo,
      seat_label: `${row.row}${col}`,
      row: row.row,
      col,
      tier: row.tier,
      price: row.price,
    };
  }

  function seatLabel(seatNo) {
    if (typeof seatNo !== 'number' || !Number.isInteger(seatNo) || seatNo < 1 || seatNo > MAX_SEATS) return '';
    return seatInfo(seatNo).seat_label;
  }

  function seatNoFromLabel(label) {
    if (typeof label !== 'string') return null;
    const match = /^\s*([A-Za-z])\s*-?\s*([1-9])\s*$/.exec(label);
    if (!match) return null;
    const row = ROW_BY_LETTER[match[1].toUpperCase()];
    const col = Number(match[2]);
    if (!row || col < 1 || col > SEATS_PER_ROW) return null;
    return row.first_seat_no + col - 1;
  }

  // ------------------------------------------------------------------------
  // Validation (mirrors ticket_core.py)
  // ------------------------------------------------------------------------

  const CONTROL_RE = /[\x00-\x1f\x7f]/;
  const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  const PHONE_RE = /^[0-9+()\-.\s]{7,20}$/;

  function validateName(payload, field = 'name') {
    const value = payload[field];
    if (value === undefined || value === null || (typeof value === 'string' && !value.trim())) {
      throw validationError('Passenger name is required.', field);
    }
    if (typeof value !== 'string') throw validationError('Passenger name must be text.', field);
    const name = value.trim().replace(/\s+/g, ' ');
    if (CONTROL_RE.test(name)) throw validationError('Passenger name contains invalid characters.', field);
    if (name.includes('<') || name.includes('>')) {
      throw validationError('Passenger name contains characters that are not allowed.', field);
    }
    if (name.length < 2) throw validationError('Passenger name must be at least 2 characters.', field);
    if (name.length > 60) throw validationError('Passenger name must be at most 60 characters.', field);
    return name;
  }

  function validateAge(payload, field = 'age') {
    const value = payload[field];
    if (typeof value !== 'number' || !Number.isInteger(value)) {
      throw validationError('Age must be a whole number between 1 and 120.', field);
    }
    if (value < 1 || value > 120) throw validationError('Age must be between 1 and 120.', field);
    return value;
  }

  function validateEmail(payload, field = 'email') {
    const value = payload[field];
    if (value === undefined || value === null || (typeof value === 'string' && !value.trim())) {
      throw validationError('Email address is required.', field);
    }
    if (typeof value !== 'string') throw validationError('Email address must be text.', field);
    const email = value.trim().toLowerCase();
    if (CONTROL_RE.test(value) || email.length > 120 || !EMAIL_RE.test(email)) {
      throw validationError('Enter a valid email address, e.g. you@example.com.', field);
    }
    return email;
  }

  function validatePhone(payload, field = 'phone') {
    const value = payload[field];
    if (value === undefined || value === null) return '';
    if (typeof value !== 'string') throw validationError('Phone number must be text.', field);
    const phone = value.trim().replace(/\s+/g, ' ');
    if (!phone) return '';
    const digits = (phone.match(/\d/g) || []).length;
    if (phone.length > 20 || !PHONE_RE.test(phone) || digits < 7) {
      throw validationError('Enter a valid phone number with at least 7 digits, or leave it blank.', field);
    }
    return phone;
  }

  function validatePromo(payload, field = 'promo_code') {
    const value = payload[field];
    if (value === undefined || value === null) return [null, 0];
    if (typeof value !== 'string') throw validationError('Promo code must be text.', field);
    const code = value.trim().toUpperCase();
    if (!code) return [null, 0];
    if (!Object.prototype.hasOwnProperty.call(PROMOS, code)) {
      throw localError('INVALID_PROMO', `Promo code "${code}" is not valid.`, 422, { field });
    }
    return [code, PROMOS[code]];
  }

  function parseIntParam(value, defaultValue, field, low, high) {
    if (value === undefined || value === null || value === '') return defaultValue;
    if (typeof value !== 'string' || !/^[+-]?\d+$/.test(String(value).trim())) {
      throw validationError(`${field} must be a whole number.`, field);
    }
    const number = Number(String(value).trim());
    if (number < low || number > high) {
      throw validationError(`${field} must be between ${low} and ${high}.`, field);
    }
    return number;
  }

  // ------------------------------------------------------------------------
  // Storage
  // ------------------------------------------------------------------------

  const memoryStore = { raw: null };
  let storageBroken = false;

  function storageGet() {
    if (!storageBroken && root.localStorage) {
      try {
        return root.localStorage.getItem(STORAGE_KEY);
      } catch (err) {
        storageBroken = true;
      }
    }
    return memoryStore.raw;
  }

  function storageSet(raw) {
    if (!storageBroken && root.localStorage) {
      try {
        root.localStorage.setItem(STORAGE_KEY, raw);
        return;
      } catch (err) {
        storageBroken = true;
      }
    }
    memoryStore.raw = raw;
  }

  function blankState(revision = 0) {
    return {
      version: 1,
      revision,
      nextTicketId: INITIAL_TICKET_ID,
      waitlist_seq: 0,
      stack_seq: 0,
      history_seq: 0,
      tickets: [],
      waitlist: [],
      stack: [],
      history: [],
    };
  }

  function isValidState(value) {
    return (
      value &&
      value.version === 1 &&
      typeof value.revision === 'number' &&
      typeof value.nextTicketId === 'number' &&
      typeof value.waitlist_seq === 'number' &&
      typeof value.stack_seq === 'number' &&
      typeof value.history_seq === 'number' &&
      Array.isArray(value.tickets) &&
      Array.isArray(value.waitlist) &&
      Array.isArray(value.stack) &&
      Array.isArray(value.history)
    );
  }

  function loadState() {
    const raw = storageGet();
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        if (isValidState(parsed)) return parsed;
      } catch (err) {
        /* corrupt storage falls through to a fresh demo state */
      }
    }
    const seeded = createSeedState();
    storageSet(JSON.stringify(seeded));
    return seeded;
  }

  function saveState(state) {
    storageSet(JSON.stringify(state));
  }

  // ------------------------------------------------------------------------
  // Domain helpers
  // ------------------------------------------------------------------------

  function ticketDict(ticket) {
    const info = seatInfo(ticket.seat_no);
    return {
      ...ticket,
      base_price: roundMoney(ticket.base_price),
      fee: roundMoney(ticket.fee),
      discount: roundMoney(ticket.discount),
      total_paid: roundMoney(ticket.total_paid),
      seat_label: info.seat_label,
      seat_row: info.row,
      seat_col: info.col,
      seat_tier: info.tier,
      promoted_from_waitlist: Boolean(ticket.waitlist_id),
    };
  }

  function historyDict(entry) {
    return { ...entry, seat_label: seatLabel(entry.seat_no) };
  }

  function waitlistDict(entry, position) {
    const result = { ...entry };
    if (position !== undefined) result.position = position;
    return result;
  }

  function waitingEntries(state) {
    return state.waitlist.filter((entry) => entry.status === 'waiting').sort((a, b) => a.id - b.id);
  }

  function activeTickets(state) {
    return state.tickets.filter((ticket) => ACTIVE.includes(ticket.status));
  }

  function occupiedSeatSet(state) {
    return new Set(activeTickets(state).map((ticket) => ticket.seat_no));
  }

  function ticketById(state, ticketId) {
    return state.tickets.find((ticket) => ticket.ticket_id === ticketId) || null;
  }

  function requireTicket(state, ticketId) {
    const ticket = ticketById(state, ticketId);
    if (!ticket) {
      throw localError('TICKET_NOT_FOUND', `Ticket #${ticketId} was not found.`, 404);
    }
    return ticket;
  }

  function parseTicketId(segment) {
    if (!/^\d+$/.test(String(segment || ''))) {
      throw localError('TICKET_NOT_FOUND', 'Ticket was not found.', 404);
    }
    const id = Number(segment);
    if (!Number.isSafeInteger(id) || id < 1) {
      throw localError('TICKET_NOT_FOUND', 'Ticket was not found.', 404);
    }
    return id;
  }

  function addHistory(state, ticketId, name, seatNo, action, detail, now) {
    state.history_seq += 1;
    state.history.push({
      id: state.history_seq,
      ticket_id: ticketId,
      name,
      seat_no: seatNo,
      action,
      detail,
      created_at: now || utcnow(),
    });
    if (state.history.length > MAX_HISTORY) {
      state.history.splice(0, state.history.length - MAX_HISTORY);
    }
  }

  function priceFor(tier, percent) {
    const base = TIER_BY_NAME[tier].price;
    const fee = BOOKING_FEE;
    const discount = percent ? roundMoney((base * percent) / 100) : 0;
    const total = roundMoney(base - discount + fee);
    return { base: roundMoney(base), fee: roundMoney(fee), discount, total };
  }

  // ------------------------------------------------------------------------
  // Mutations
  // ------------------------------------------------------------------------

  function bookTicket(state, payload, now) {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      throw validationError('Request body must be a JSON object.');
    }
    const name = validateName(payload);
    const age = validateAge(payload);
    const email = validateEmail(payload);
    const phone = validatePhone(payload);
    const [promoCode, percent] = validatePromo(payload);
    let requestedSeat = null;
    const rawSeat = payload.seat_no;
    if (rawSeat !== undefined && rawSeat !== null && rawSeat !== '') {
      requestedSeat = seatInfo(rawSeat).seat_no;
    }

    const occupied = occupiedSeatSet(state);
    let chosen;
    if (requestedSeat !== null) {
      if (occupied.has(requestedSeat)) {
        const label = seatLabel(requestedSeat);
        throw localError('SEAT_TAKEN', `Seat ${label} was just taken. Please choose another seat.`, 409, {
          field: 'seat_no',
          seat_no: requestedSeat,
        });
      }
      chosen = requestedSeat;
    } else {
      chosen = -1;
      for (let no = 1; no <= MAX_SEATS; no += 1) {
        if (!occupied.has(no)) { chosen = no; break; }
      }
      if (chosen === -1) {
        throw localError(
          'SOLD_OUT',
          `All ${MAX_SEATS} seats are booked. Join the waiting list and we'll promote you automatically when a seat opens.`,
          409,
        );
      }
    }

    const info = seatInfo(chosen);
    const price = priceFor(info.tier, percent);
    const ticketId = state.nextTicketId;
    state.nextTicketId += 1;
    const timestamp = now || utcnow();
    const ticket = {
      ticket_id: ticketId,
      name,
      age,
      email,
      phone,
      seat_no: chosen,
      tier: info.tier,
      base_price: price.base,
      fee: price.fee,
      discount: price.discount,
      total_paid: price.total,
      promo_code: promoCode,
      status: 'confirmed',
      waitlist_id: null,
      created_at: timestamp,
      updated_at: timestamp,
      checked_in_at: null,
      cancelled_at: null,
    };
    state.tickets.push(ticket);
    let detail = `Seat ${info.seat_label} · ${info.tier} · ${moneyText(price.total)}`;
    if (promoCode) detail += ` · promo ${promoCode}`;
    addHistory(state, ticketId, name, chosen, 'BOOKED', detail, timestamp);
    state.revision += 1;
    return {
      data: {
        ticket: ticketDict(ticket),
        message: `Booking confirmed — ticket #${ticketId}, seat ${info.seat_label}.`,
      },
      event: {
        action: 'ticket.booked',
        message: `Seat ${info.seat_label} (${info.tier}) was just booked.`,
        ticket_id: ticketId,
        seat_no: chosen,
      },
    };
  }

  function joinWaitlist(state, payload, now) {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      throw validationError('Request body must be a JSON object.');
    }
    const name = validateName(payload);
    const age = validateAge(payload);
    const email = validateEmail(payload);
    const phone = validatePhone(payload);
    const waiting = waitingEntries(state);
    if (waiting.length >= MAX_WAITLIST) {
      throw localError('WAITLIST_FULL', `The waiting list is full (${MAX_WAITLIST} passengers). Please try again later.`, 409);
    }
    const existingIndex = waiting.findIndex((entry) => entry.email === email);
    if (existingIndex !== -1) {
      throw localError(
        'ALREADY_WAITLISTED',
        `This email is already on the waiting list (position #${existingIndex + 1}).`,
        409,
        { field: 'email', position: existingIndex + 1, entry_id: waiting[existingIndex].id },
      );
    }
    state.waitlist_seq += 1;
    const timestamp = now || utcnow();
    const position = waiting.length + 1;
    const entry = {
      id: state.waitlist_seq,
      name,
      age,
      email,
      phone,
      joined_at: timestamp,
      status: 'waiting',
      promoted_ticket_id: null,
      promoted_at: null,
      left_at: null,
    };
    state.waitlist.push(entry);
    addHistory(state, 0, name, 0, 'WAITLISTED', `Queue position #${position}`, timestamp);
    state.revision += 1;
    const message = `${name} joined the waiting list at position #${position}.`;
    return {
      data: { entry: waitlistDict(entry, position), message },
      event: { action: 'waitlist.joined', message, waitlist_id: entry.id },
    };
  }

  function leaveWaitlist(state, entryId, now) {
    const entry = state.waitlist.find((item) => item.id === entryId);
    if (!entry) throw localError('WAITLIST_NOT_FOUND', 'That waiting-list entry was not found.', 404);
    if (entry.status !== 'waiting') {
      throw localError('NOT_WAITING', `${entry.name} is no longer on the waiting list.`, 409);
    }
    const waiting = waitingEntries(state);
    const position = waiting.findIndex((item) => item.id === entryId) + 1;
    const timestamp = now || utcnow();
    entry.status = 'left';
    entry.left_at = timestamp;
    addHistory(state, 0, entry.name, 0, 'LEFT_WAITLIST', `Left waiting list from position #${position}`, timestamp);
    state.revision += 1;
    const message = `${entry.name} left the waiting list.`;
    return {
      data: { entry: waitlistDict(entry, position), message },
      event: { action: 'waitlist.left', message, waitlist_id: entry.id },
    };
  }

  function promoteNext(state, seatNo, now) {
    const waiting = waitingEntries(state);
    if (!waiting.length) return null;
    const entry = waiting[0];
    const info = seatInfo(seatNo);
    const price = priceFor(info.tier, 0);
    const ticketId = state.nextTicketId;
    state.nextTicketId += 1;
    const ticket = {
      ticket_id: ticketId,
      name: entry.name,
      age: entry.age,
      email: entry.email,
      phone: entry.phone,
      seat_no: seatNo,
      tier: info.tier,
      base_price: price.base,
      fee: price.fee,
      discount: price.discount,
      total_paid: price.total,
      promo_code: null,
      status: 'confirmed',
      waitlist_id: entry.id,
      created_at: now,
      updated_at: now,
      checked_in_at: null,
      cancelled_at: null,
    };
    state.tickets.push(ticket);
    entry.status = 'promoted';
    entry.promoted_at = now;
    entry.promoted_ticket_id = ticketId;
    addHistory(
      state,
      ticketId,
      entry.name,
      seatNo,
      'PROMOTED',
      `Auto-promoted from waiting list to ${info.seat_label} · ${moneyText(price.total)}`,
      now,
    );
    return ticketDict(ticket);
  }

  function cancelTicket(state, ticketId, now) {
    const row = requireTicket(state, ticketId);
    if (row.status === 'checked_in') {
      throw localError('ALREADY_CHECKED_IN', 'This ticket has already been checked in and can no longer be cancelled.', 409);
    }
    if (row.status === 'cancelled') {
      throw localError('ALREADY_CANCELLED', 'This ticket is already cancelled.', 409);
    }
    if (state.stack.length >= MAX_STACK) {
      throw localError(
        'STACK_FULL',
        `The cancelled-ticket stack is full (${MAX_STACK}). Restore a ticket before cancelling another.`,
        409,
      );
    }
    const timestamp = now || utcnow();
    const seatNo = row.seat_no;
    const refund = roundMoney(row.total_paid);
    const label = seatLabel(seatNo);
    row.status = 'cancelled';
    row.cancelled_at = timestamp;
    row.updated_at = timestamp;
    state.stack_seq += 1;
    state.stack.push({
      stack_id: state.stack_seq,
      ticket_id: ticketId,
      seat_no: seatNo,
      refund_amount: refund,
      cancelled_at: timestamp,
    });
    addHistory(state, ticketId, row.name, seatNo, 'CANCELLED', `Refund ${moneyText(refund)} · seat ${label} released`, timestamp);
    const promoted = promoteNext(state, seatNo, timestamp);
    state.revision += 1;
    let message = `Ticket #${ticketId} cancelled. Refund of ${moneyText(refund)} issued.`;
    if (promoted) message += ` ${promoted.name} was auto-promoted to seat ${promoted.seat_label}.`;
    return {
      data: { ticket: ticketDict(row), refund, promoted_ticket: promoted, message },
      event: {
        action: 'ticket.cancelled',
        message,
        ticket_id: ticketId,
        seat_no: seatNo,
        promoted_ticket_id: promoted ? promoted.ticket_id : null,
      },
    };
  }

  function restoreTicket(state, ticketId, now) {
    const row = requireTicket(state, ticketId);
    if (row.status !== 'cancelled') throw localError('NOT_CANCELLED', `Ticket #${ticketId} is not cancelled.`, 409);
    const stackIndex = state.stack.findIndex((entry) => entry.ticket_id === ticketId);
    if (stackIndex === -1) {
      throw localError('NOT_IN_STACK', `Ticket #${ticketId} is not on the cancelled-ticket stack.`, 409);
    }
    const occupied = occupiedSeatSet(state);
    if (occupied.size >= MAX_SEATS) {
      throw localError('NO_SEATS', 'No seats are available, so this ticket cannot be restored right now.', 409);
    }
    const originalSeat = row.seat_no;
    let newSeat;
    if (!occupied.has(originalSeat)) {
      newSeat = originalSeat;
    } else {
      const originalTier = seatInfo(originalSeat).tier;
      newSeat = -1;
      for (let no = 1; no <= MAX_SEATS; no += 1) {
        if (!occupied.has(no) && seatInfo(no).tier === originalTier) { newSeat = no; break; }
      }
      if (newSeat === -1) {
        for (let no = 1; no <= MAX_SEATS; no += 1) {
          if (!occupied.has(no)) { newSeat = no; break; }
        }
      }
    }
    const timestamp = now || utcnow();
    state.stack.splice(stackIndex, 1);
    row.seat_no = newSeat;
    row.status = 'confirmed';
    row.cancelled_at = null;
    row.updated_at = timestamp;
    const oldLabel = seatLabel(originalSeat);
    const newLabel = seatLabel(newSeat);
    const seatChanged = newSeat !== originalSeat;
    let detail;
    let message;
    if (seatChanged) {
      detail = `Restored to ${newLabel} (original seat ${oldLabel} was taken) · refund reversed · original price honored`;
      message = `Ticket #${ticketId} restored to seat ${newLabel} — original seat ${oldLabel} was taken.`;
    } else {
      detail = `Restored to ${newLabel} · refund of ${moneyText(row.total_paid)} reversed`;
      message = `Ticket #${ticketId} restored to seat ${newLabel}.`;
    }
    addHistory(state, ticketId, row.name, newSeat, 'RESTORED', detail, timestamp);
    state.revision += 1;
    return {
      data: {
        ticket: ticketDict(row),
        seat_changed: seatChanged,
        previous_seat_label: oldLabel,
        previous_seat_no: originalSeat,
        in_stack: false,
        message,
      },
      event: { action: 'ticket.restored', message, ticket_id: ticketId, seat_no: newSeat },
    };
  }

  function checkinTicket(state, ticketId, now) {
    const row = requireTicket(state, ticketId);
    if (row.status === 'cancelled') {
      throw localError('TICKET_CANCELLED', 'This ticket is cancelled and cannot be checked in.', 409);
    }
    if (row.status === 'checked_in') {
      throw localError('ALREADY_CHECKED_IN', `Ticket #${ticketId} has already been checked in.`, 409, {
        checked_in_at: row.checked_in_at,
      });
    }
    const timestamp = now || utcnow();
    row.status = 'checked_in';
    row.checked_in_at = timestamp;
    row.updated_at = timestamp;
    const label = seatLabel(row.seat_no);
    addHistory(state, ticketId, row.name, row.seat_no, 'CHECKED_IN', `Checked in at door · seat ${label}`, timestamp);
    state.revision += 1;
    const message = `Ticket #${ticketId} checked in — welcome, ${row.name}!`;
    return {
      data: { ticket: ticketDict(row), message },
      event: { action: 'ticket.checked_in', message, ticket_id: ticketId, seat_no: row.seat_no },
    };
  }

  function resetStateInPlace(state, confirm) {
    if (confirm !== 'RESET') {
      throw localError('RESET_NOT_CONFIRMED', 'Type "RESET" to confirm clearing all box-office data.', 422, { field: 'confirm' });
    }
    const revision = (state.revision || 0) + 1;
    const fresh = blankState(revision);
    Object.keys(fresh).forEach((key) => { state[key] = fresh[key]; });
    const message = 'Box office reset. All bookings, waitlist entries, cancelled tickets and history were cleared.';
    return {
      data: { message, revision },
      event: { action: 'boxoffice.reset', message },
    };
  }

  // ------------------------------------------------------------------------
  // Queries
  // ------------------------------------------------------------------------

  function listSeats(state) {
    const rows = state.tickets.filter((ticket) => ACTIVE.includes(ticket.status));
    const occupied = new Map(rows.map((row) => [row.seat_no, row]));
    let confirmed = 0;
    let checkedIn = 0;
    const seats = [];
    for (let no = 1; no <= MAX_SEATS; no += 1) {
      const info = seatInfo(no);
      const row = occupied.get(no);
      if (row) {
        if (row.status === 'checked_in') checkedIn += 1;
        else confirmed += 1;
      }
      seats.push({
        ...info,
        status: row ? 'occupied' : 'available',
        ticket_id: row ? row.ticket_id : null,
        checked_in: Boolean(row && row.status === 'checked_in'),
      });
    }
    const waiting = waitingEntries(state).length;
    const occupiedCount = confirmed + checkedIn;
    return {
      seats,
      summary: {
        total: MAX_SEATS,
        occupied: occupiedCount,
        available: MAX_SEATS - occupiedCount,
        confirmed,
        checked_in: checkedIn,
        waitlist_count: waiting,
        stack_depth: state.stack.length,
        next_ticket_id: state.nextTicketId,
        occupancy_percent: round1((occupiedCount / MAX_SEATS) * 100),
      },
      revision: state.revision,
    };
  }

  function searchTickets(state, params) {
    const status = params.get('status') || 'all';
    if (!['all', 'active', 'confirmed', 'checked_in', 'cancelled'].includes(status)) {
      throw validationError('status must be one of: all, active, confirmed, checked_in, cancelled.', 'status');
    }
    const limit = parseIntParam(params.get('limit'), 100, 'limit', 1, 500);
    const offset = parseIntParam(params.get('offset'), 0, 'offset', 0, 1000000000);
    const query = (params.get('q') || '').trim();
    if (query.length > 100) throw validationError('Search query must be at most 100 characters.', 'q');

    const lowered = query.toLowerCase();
    const numeric = /^#?\d+$/.test(query) ? Number(query.replace('#', '')) : null;
    const labelSeat = seatNoFromLabel(query);
    const filtered = state.tickets.filter((ticket) => {
      if (status === 'active' && !ACTIVE.includes(ticket.status)) return false;
      if (status !== 'all' && status !== 'active' && ticket.status !== status) return false;
      if (!query) return true;
      if (ticket.name.toLowerCase().includes(lowered)) return true;
      if (ticket.email.toLowerCase().includes(lowered)) return true;
      if ((ticket.phone || '').toLowerCase().includes(lowered)) return true;
      if (numeric !== null && (ticket.ticket_id === numeric || ticket.seat_no === numeric)) return true;
      if (labelSeat !== null && ticket.seat_no === labelSeat) return true;
      return false;
    });
    filtered.sort((a, b) => b.ticket_id - a.ticket_id);
    return {
      tickets: filtered.slice(offset, offset + limit).map(ticketDict),
      total: filtered.length,
      limit,
      offset,
      query,
      status,
    };
  }

  function ticketDetail(state, ticketId) {
    const row = requireTicket(state, ticketId);
    const ticket = ticketDict(row);
    const history = state.history
      .filter((entry) => entry.ticket_id === ticketId)
      .map(historyDict);
    const stackIndex = state.stack.findIndex((entry) => entry.ticket_id === ticketId);
    let stackEntry = null;
    if (stackIndex !== -1) {
      const entry = state.stack[stackIndex];
      const above = state.stack.length - 1 - stackIndex;
      stackEntry = {
        stack_id: entry.stack_id,
        seat_no: entry.seat_no,
        seat_label: seatLabel(entry.seat_no),
        refund_amount: roundMoney(entry.refund_amount),
        cancelled_at: entry.cancelled_at,
        position_from_top: above + 1,
        depth: state.stack.length,
        is_top: above === 0,
      };
    }
    const waitlistRow = state.waitlist.find((entry) => entry.promoted_ticket_id === ticketId);
    return {
      ticket,
      history,
      in_stack: stackEntry !== null,
      stack_entry: stackEntry,
      waitlist_entry: waitlistRow ? { ...waitlistRow } : null,
    };
  }

  function listWaitlist(state) {
    const waiting = waitingEntries(state);
    const entries = waiting.map((entry, index) => waitlistDict(entry, index + 1));
    const promotedRows = state.waitlist
      .filter((entry) => entry.status === 'promoted')
      .sort((a, b) => {
        const at = String(b.promoted_at || '').localeCompare(String(a.promoted_at || ''));
        return at !== 0 ? at : b.id - a.id;
      })
      .slice(0, 5)
      .map((entry) => {
        const ticket = ticketById(state, entry.promoted_ticket_id);
        return {
          id: entry.id,
          name: entry.name,
          email: entry.email,
          promoted_ticket_id: entry.promoted_ticket_id,
          promoted_at: entry.promoted_at,
          seat_no: ticket ? ticket.seat_no : 0,
          seat_label: ticket ? seatLabel(ticket.seat_no) : '',
          ticket_id: entry.promoted_ticket_id,
        };
      });
    return {
      capacity: MAX_WAITLIST,
      count: entries.length,
      entries,
      recent_promoted: promotedRows,
    };
  }

  function listStack(state) {
    const entries = state.stack
      .slice()
      .sort((a, b) => b.stack_id - a.stack_id)
      .map((entry, index) => {
        const ticket = ticketById(state, entry.ticket_id);
        return {
          stack_id: entry.stack_id,
          ticket_id: entry.ticket_id,
          seat_no: entry.seat_no,
          refund_amount: roundMoney(entry.refund_amount),
          cancelled_at: entry.cancelled_at,
          name: ticket ? ticket.name : '',
          email: ticket ? ticket.email : '',
          tier: ticket ? ticket.tier : '',
          total_paid: ticket ? roundMoney(ticket.total_paid) : 0,
          seat_label: seatLabel(entry.seat_no),
          is_top: index === 0,
          depth_position: index + 1,
        };
      });
    return { capacity: MAX_STACK, depth: entries.length, entries };
  }

  function listHistory(state, params) {
    const action = params.get('action') || 'all';
    if (action !== 'all' && !HISTORY_ACTIONS.includes(action)) {
      throw validationError("action must be 'all' or one of: " + HISTORY_ACTIONS.join(', ') + '.', 'action');
    }
    const limit = parseIntParam(params.get('limit'), 500, 'limit', 1, 500);
    const offset = parseIntParam(params.get('offset'), 0, 'offset', 0, 1000000000);
    const query = (params.get('q') || '').trim();
    if (query.length > 100) throw validationError('Search query must be at most 100 characters.', 'q');
    const lowered = query.toLowerCase();
    const numeric = /^#?\d+$/.test(query) ? Number(query.replace('#', '')) : null;
    const labelSeat = seatNoFromLabel(query);

    const matching = state.history
      .slice()
      .sort((a, b) => b.id - a.id)
      .filter((entry) => {
        if (action !== 'all' && entry.action !== action) return false;
        if (!query) return true;
        if (entry.name.toLowerCase().includes(lowered)) return true;
        if ((entry.detail || '').toLowerCase().includes(lowered)) return true;
        if (entry.action.toLowerCase().includes(lowered)) return true;
        if (numeric !== null && (entry.ticket_id === numeric || entry.seat_no === numeric)) return true;
        if (labelSeat !== null && entry.seat_no === labelSeat) return true;
        return false;
      });
    return {
      entries: matching.slice(offset, offset + limit).map(historyDict),
      total: matching.length,
      total_all: state.history.length,
      capacity: MAX_HISTORY,
      limit,
      offset,
      action,
      query,
    };
  }

  function dashboard(state) {
    const counts = { confirmed: 0, checked_in: 0, cancelled: 0 };
    state.tickets.forEach((ticket) => { counts[ticket.status] = (counts[ticket.status] || 0) + 1; });
    const confirmed = counts.confirmed;
    const checkedIn = counts.checked_in;
    const cancelled = counts.cancelled;
    const occupied = confirmed + checkedIn;
    const available = MAX_SEATS - occupied;

    const waitCounts = { waiting: 0, promoted: 0, left: 0 };
    state.waitlist.forEach((entry) => { waitCounts[entry.status] = (waitCounts[entry.status] || 0) + 1; });
    const stackDepth = state.stack.length;
    const nextId = state.nextTicketId;

    const active = state.tickets.filter((ticket) => ACTIVE.includes(ticket.status));
    const cancelledTickets = state.tickets.filter((ticket) => ticket.status === 'cancelled');
    const activeRevenue = roundMoney(active.reduce((sum, ticket) => sum + Number(ticket.total_paid || 0), 0));
    const refunded = roundMoney(cancelledTickets.reduce((sum, ticket) => sum + Number(ticket.total_paid || 0), 0));

    const byTier = {};
    TIERS.forEach((tier) => {
      byTier[tier.name] = { tickets: 0, revenue: 0, price: tier.price, color: tier.color };
    });
    active.forEach((ticket) => {
      if (byTier[ticket.tier]) {
        byTier[ticket.tier].tickets += 1;
        byTier[ticket.tier].revenue = roundMoney(byTier[ticket.tier].revenue + Number(ticket.total_paid || 0));
      }
    });

    const byAction = {};
    state.history.forEach((entry) => { byAction[entry.action] = (byAction[entry.action] || 0) + 1; });

    const recentCheckins = state.tickets
      .filter((ticket) => ticket.status === 'checked_in')
      .sort((a, b) => {
        const at = String(b.checked_in_at || '').localeCompare(String(a.checked_in_at || ''));
        return at !== 0 ? at : b.ticket_id - a.ticket_id;
      })
      .slice(0, 5)
      .map((ticket) => ({
        ticket_id: ticket.ticket_id,
        name: ticket.name,
        seat_no: ticket.seat_no,
        seat_label: seatLabel(ticket.seat_no),
        checked_in_at: ticket.checked_in_at,
      }));

    return {
      generated_at: utcnow(),
      revision: state.revision,
      seats: {
        total: MAX_SEATS,
        confirmed,
        checked_in: checkedIn,
        occupied,
        available,
        occupancy_percent: round1((occupied / MAX_SEATS) * 100),
      },
      waitlist: {
        waiting: waitCounts.waiting,
        capacity: MAX_WAITLIST,
        promoted_total: waitCounts.promoted,
        left_total: waitCounts.left,
        percent_full: round1((waitCounts.waiting / MAX_WAITLIST) * 100),
      },
      stack: {
        depth: stackDepth,
        capacity: MAX_STACK,
        percent_full: round1((stackDepth / MAX_STACK) * 100),
      },
      tickets: {
        issued_total: nextId - INITIAL_TICKET_ID,
        active_total: occupied,
        cancelled_current: cancelled,
        next_ticket_id: nextId,
      },
      revenue: {
        active_revenue: activeRevenue,
        refunded_amount: refunded,
        average_active_ticket: occupied ? roundMoney(activeRevenue / occupied) : 0,
        by_tier: byTier,
      },
      activity: {
        total: state.history.length,
        capacity: MAX_HISTORY,
        by_action: byAction,
      },
      recent_checkins: recentCheckins,
    };
  }

  // ------------------------------------------------------------------------
  // Downloads: calendar invite & CSV exports
  // ------------------------------------------------------------------------

  function icsEscape(text) {
    return String(text)
      .replace(/\\/g, '\\\\')
      .replace(/;/g, '\\;')
      .replace(/,/g, '\\,')
      .replace(/\n/g, '\\n');
  }

  function compactEventDate(offsetMinutes) {
    const base = new Date(`${EVENT.date}Z`);
    const date = new Date(base.getTime() + offsetMinutes * 60000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}${pad(date.getUTCDate())}T${pad(date.getUTCHours())}${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}`;
  }

  function calendarFile(state, ticketId) {
    const row = requireTicket(state, ticketId);
    const ticket = ticketDict(row);
    if (ticket.status === 'cancelled') {
      throw localError('TICKET_CANCELLED', 'Cancelled tickets cannot be added to a calendar.', 409);
    }
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
    const description = `Ticket #${ticket.ticket_id} · Seat ${ticket.seat_label} (${ticket.tier}) · Attendee: ${ticket.name}. ${EVENT.doors_label}. Present this ticket (or ticket ID) at the door.`;
    const lines = [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      "PRODID:-//Bookmarkd//Ticket Booking//EN",
      'CALSCALE:GREGORIAN',
      'METHOD:PUBLISH',
      'BEGIN:VEVENT',
      `UID:ticket-${ticket.ticket_id}@bookmarkd.boxoffice`,
      `DTSTAMP:${stamp}`,
      `DTSTART:${compactEventDate(0)}`,
      `DTEND:${compactEventDate(150)}`,
      `SUMMARY:${icsEscape(`${EVENT.title} — ${EVENT.tagline.split(' · ')[0]}`)}`,
      `LOCATION:${icsEscape(`${EVENT.venue}, ${EVENT.city}`)}`,
      `DESCRIPTION:${icsEscape(description)}`,
      'END:VEVENT',
      'END:VCALENDAR',
    ];
    return {
      text: lines.join('\r\n') + '\r\n',
      filename: `kaleido-ticket-${ticket.ticket_id}.ics`,
      type: 'text/calendar;charset=utf-8',
    };
  }

  function csvSafe(value) {
    let result = value === null || value === undefined ? '' : value;
    if (typeof result === 'string' && /^[=+\-@\t\r]/.test(result)) result = `'${result}`;
    return result;
  }

  function csvLine(values) {
    return values.map((value) => {
      const safe = csvSafe(value);
      const text = String(safe);
      return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    }).join(',');
  }

  function ticketsCsv(state) {
    const columns = [
      'ticket_id', 'name', 'age', 'email', 'phone', 'seat_no', 'seat_label', 'tier', 'status',
      'base_price', 'fee', 'discount', 'total_paid', 'promo_code', 'created_at', 'updated_at',
      'checked_in_at', 'cancelled_at',
    ];
    const lines = [columns.join(',')];
    state.tickets
      .slice()
      .sort((a, b) => a.ticket_id - b.ticket_id)
      .forEach((row) => {
        const ticket = ticketDict(row);
        lines.push(csvLine(columns.map((col) => (ticket[col] === null || ticket[col] === undefined ? '' : ticket[col]))));
      });
    return {
      text: lines.join('\n') + '\n',
      filename: 'bookmarkd-tickets.csv',
      type: 'text/csv;charset=utf-8',
    };
  }

  function historyCsv(state) {
    const columns = ['id', 'created_at', 'action', 'ticket_id', 'name', 'seat_no', 'seat_label', 'detail'];
    const lines = [columns.join(',')];
    state.history
      .slice()
      .sort((a, b) => a.id - b.id)
      .forEach((row) => {
        const entry = historyDict(row);
        lines.push(csvLine(columns.map((col) => (entry[col] === null || entry[col] === undefined ? '' : entry[col]))));
      });
    return {
      text: lines.join('\n') + '\n',
      filename: 'bookmarkd-activity-history.csv',
      type: 'text/csv;charset=utf-8',
    };
  }

  function download(path) {
    const url = new URL(path, 'http://localhost');
    const state = loadState();
    const icsMatch = /^\/api\/tickets\/(\d+)\/calendar\.ics$/.exec(url.pathname);
    if (icsMatch) return calendarFile(state, parseTicketId(icsMatch[1]));
    if (url.pathname === '/api/export/tickets.csv') return ticketsCsv(state);
    if (url.pathname === '/api/export/history.csv') return historyCsv(state);
    throw localError('NOT_FOUND', 'Download not found.', 404);
  }

  // ------------------------------------------------------------------------
  // Demo seed (first visit only)
  // ------------------------------------------------------------------------

  function createSeedState() {
    const state = blankState(0);
    const now = utcnow();
    const people = [
      ['Maya Chen', 29, 'maya.chen@example.com', '+1 555 010 2030', 1, 'NEON10'],
      ['Leo Park', 34, 'leo.park@example.com', '', 2, null],
      ['Aria Singh', 26, 'aria.singh@example.com', '+1 555 010 2032', 3, 'ENCORE20'],
      ['Noah Williams', 27, 'noah.w@example.com', '', 4, null],
      ['Zoe Kim', 28, 'zoe.kim@example.com', '', 5, 'NEON10'],
      ['Omar Hassan', 31, 'o.hassan@example.com', '+1 555 010 2035', 6, null],
      ['Lily Chen', 24, 'lily.chen@example.com', '', 7, null],
      ['Ethan Brooks', 36, 'ethan.b@example.com', '', 8, null],
      ['Priya Nair', 29, 'priya.nair@example.com', '+1 555 010 2038', 9, 'NEON10'],
      ['Diego Alvarez', 33, 'diego.a@example.com', '', 10, null],
      ['Sofia Rossi', 25, 'sofia.rossi@example.com', '', 11, null],
    ];
    people.forEach(([name, age, email, phone, seatNo, promo]) => {
      bookTicket(state, { name, age, email, phone, seat_no: seatNo, promo_code: promo }, now);
    });
    const waiters = [
      ['Nina Patel', 30, 'nina.patel@example.com', '+1 555 020 1001'],
      ['Theo Martin', 41, 'theo.martin@example.com', ''],
      ['Amara Okafor', 27, 'amara.o@example.com', '+1 555 020 1003'],
      ['Jonas Weber', 38, 'jonas.weber@example.com', ''],
      ['Hana Sato', 23, 'hana.sato@example.com', '+1 555 020 1005'],
      ['Ravi Menon', 35, 'ravi.menon@example.com', ''],
      ['Elena Petrova', 32, 'elena.p@example.com', ''],
    ];
    waiters.forEach(([name, age, email, phone]) => {
      joinWaitlist(state, { name, age, email, phone }, now);
    });
    checkinTicket(state, 1002, now);
    checkinTicket(state, 1006, now);
    cancelTicket(state, 1004, now);
    cancelTicket(state, 1011, now);
    return state;
  }

  // ------------------------------------------------------------------------
  // Request execution
  // ------------------------------------------------------------------------

  function execute(method, rawPath, body, headers, options) {
    const opts = options || {};
    const url = new URL(rawPath, 'http://localhost');
    const segs = url.pathname.split('/').filter(Boolean);
    if (segs[0] !== 'api') throw localError('NOT_FOUND', 'API endpoint not found.', 404);
    const params = url.searchParams;
    const clientId = (headers && (headers['X-Client-Id'] || headers['x-client-id'])) || '';
    const state = loadState();
    const respond = (result, persist) => {
      if (persist) {
        saveState(state);
        if (!opts.silent && result.event) {
          publishEvent({
            ...result.event,
            revision: state.revision,
            client_id: clientId,
            at: utcnow(),
          });
        }
      }
      return result.data;
    };
    const mutate = (result) => respond(result, true);

    // GET routes
    if (method === 'GET') {
      if (segs[1] === 'health' && segs.length === 2) {
        return { status: 'ok', service: 'bookmarkd', time: utcnow(), uptime_seconds: 0, revision: state.revision, sse_clients: 0 };
      }
      if (segs[1] === 'event' && segs.length === 2) return publicEvent();
      if (segs[1] === 'seats' && segs.length === 2) return listSeats(state);
      if (segs[1] === 'dashboard' && segs.length === 2) return dashboard(state);
      if (segs[1] === 'waitlist' && segs.length === 2) return listWaitlist(state);
      if (segs[1] === 'stack' && segs.length === 2) return listStack(state);
      if (segs[1] === 'history' && segs.length === 2) return listHistory(state, params);
      if (segs[1] === 'tickets' && segs.length === 2) return searchTickets(state, params);
      if (segs[1] === 'tickets' && segs.length === 3) return ticketDetail(state, parseTicketId(segs[2]));
      throw localError('NOT_FOUND', 'API endpoint not found.', 404);
    }

    // POST / DELETE routes
    if (method === 'POST') {
      const payload = body === undefined || body === null ? {} : body;
      if (segs[1] === 'tickets' && segs.length === 2) return mutate(bookTicket(state, payload, utcnow()));
      if (segs[1] === 'waitlist' && segs.length === 2) return mutate(joinWaitlist(state, payload, utcnow()));
      if (segs[1] === 'tickets' && segs.length === 4) {
        const ticketId = parseTicketId(segs[2]);
        if (segs[3] === 'cancel') return mutate(cancelTicket(state, ticketId, utcnow()));
        if (segs[3] === 'restore') return mutate(restoreTicket(state, ticketId, utcnow()));
        if (segs[3] === 'checkin') return mutate(checkinTicket(state, ticketId, utcnow()));
      }
      if (segs[1] === 'admin' && segs[2] === 'reset' && segs.length === 3) {
        return mutate(resetStateInPlace(state, payload && payload.confirm));
      }
      throw localError('NOT_FOUND', 'API endpoint not found.', 404);
    }
    if (method === 'DELETE') {
      if (segs[1] === 'waitlist' && segs.length === 3) {
        const id = parseTicketId(segs[2]);
        const entry = state.waitlist.find((item) => item.id === id);
        if (!entry) throw localError('WAITLIST_NOT_FOUND', 'That waiting-list entry was not found.', 404);
        return mutate(leaveWaitlist(state, entry.id, utcnow()));
      }
      throw localError('NOT_FOUND', 'API endpoint not found.', 404);
    }
    throw localError('METHOD_NOT_ALLOWED', `Method ${method} is not allowed.`, 405);
  }

  async function request(path, options) {
    const opts = options || {};
    return execute((opts.method || 'GET').toUpperCase(), path, opts.body, opts.headers, { silent: false });
  }

  // ------------------------------------------------------------------------
  // Cross-tab live updates
  // ------------------------------------------------------------------------

  let channel = null;
  const listeners = new Set();

  function publishEvent(payload) {
    if (typeof root.BroadcastChannel === 'function') {
      ensureChannel();
      channel.postMessage(payload);
      return;
    }
    if (root.localStorage) {
      try {
        root.localStorage.setItem(EVENT_KEY, JSON.stringify({ ...payload, _nonce: Math.random() }));
      } catch (err) { /* storage event fallback is best-effort */ }
    }
  }

  function ensureChannel() {
    if (channel) return;
    if (typeof root.BroadcastChannel !== 'function') return;
    channel = new root.BroadcastChannel(LIVE_CHANNEL);
    if (typeof channel.unref === 'function') channel.unref();
    channel.onmessage = (event) => {
      listeners.forEach((listener) => {
        try { listener(event.data); } catch (err) { /* ignore listener errors */ }
      });
    };
  }

  function subscribe(callback) {
    listeners.add(callback);
    ensureChannel();
    let storageHandler = null;
    if (typeof root.BroadcastChannel !== 'function' && root.addEventListener) {
      storageHandler = (event) => {
        if (event.key !== EVENT_KEY || !event.newValue) return;
        try {
          const payload = JSON.parse(event.newValue);
          listeners.forEach((listener) => {
            try { listener(payload); } catch (err) { /* ignore */ }
          });
        } catch (err) { /* ignore malformed events */ }
      };
      root.addEventListener('storage', storageHandler);
    }
    return () => {
      listeners.delete(callback);
      if (storageHandler && root.removeEventListener) root.removeEventListener('storage', storageHandler);
    };
  }

  // ------------------------------------------------------------------------
  // Public bridge
  // ------------------------------------------------------------------------

  root.BookmarkdLocal = {
    version: '1.0',
    isLocal: true,
    request,
    download,
    subscribe,
    // Exposed for automated tests only; not used by the UI.
    _storageKey: STORAGE_KEY,
  };
})(typeof window !== 'undefined' ? window : globalThis);
