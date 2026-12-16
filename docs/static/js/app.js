/* ==========================================================================
   Bookmark'd Box Office — single-page app
   Vanilla JS, no build step, no external dependencies.
   ========================================================================== */

(() => {
  'use strict';

  // ------------------------------------------------------------------------
  // Constants & small helpers
  // ------------------------------------------------------------------------

  const ROUTES = ['book', 'tickets', 'waitlist', 'restore', 'activity', 'dashboard'];
  const TIER_CLASS = { VIP: 'tier-vip', Premium: 'tier-premium', Standard: 'tier-standard' };
  const STATUS_LABELS = { confirmed: 'Confirmed', checked_in: 'Checked in', cancelled: 'Cancelled' };
  const ACTION_META = {
    BOOKED: { label: 'Booked', cls: 'act-booked', icon: 'ticket' },
    WAITLISTED: { label: 'Waitlisted', cls: 'act-waitlisted', icon: 'queue' },
    PROMOTED: { label: 'Promoted', cls: 'act-promoted', icon: 'sparkles' },
    CANCELLED: { label: 'Cancelled', cls: 'act-cancelled', icon: 'x' },
    RESTORED: { label: 'Restored', cls: 'act-restored', icon: 'restore' },
    CHECKED_IN: { label: 'Checked in', cls: 'act-checked_in', icon: 'checkin' },
    LEFT_WAITLIST: { label: 'Left waitlist', cls: 'act-left_waitlist', icon: 'leave' },
  };
  const HISTORY_FILTERS = [
    ['all', 'All activity'],
    ['BOOKED', 'Booked'],
    ['WAITLISTED', 'Waitlisted'],
    ['PROMOTED', 'Promoted'],
    ['CANCELLED', 'Cancelled'],
    ['RESTORED', 'Restored'],
    ['CHECKED_IN', 'Checked in'],
    ['LEFT_WAITLIST', 'Left waitlist'],
  ];

  const moneyFormatter = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
  const money = (n) => moneyFormatter.format(Number(n) || 0);
  const price = (n) => {
    const value = Number(n) || 0;
    return Number.isInteger(value) ? `$${value.toLocaleString('en-US')}` : money(value);
  };
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
  ));
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const pad2 = (n) => String(n).padStart(2, '0');
  const round2 = (n) => Math.round((Number(n) + Number.EPSILON) * 100) / 100;

  function fmtDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  function fmtFullDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleString('en-US', {
      weekday: 'short', year: 'numeric', month: 'short', day: 'numeric',
      hour: 'numeric', minute: '2-digit', second: '2-digit',
    });
  }

  function timeAgo(iso) {
    if (!iso) return '';
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return '';
    const diff = Math.max(0, Date.now() - then) / 1000;
    if (diff < 10) return 'just now';
    if (diff < 60) return `${Math.floor(diff)}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}d ago`;
    return fmtDate(iso);
  }

  function debounce(fn, wait = 220) {
    let timer = null;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), wait);
    };
  }

  function makeClientId() {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        return window.crypto.randomUUID();
      }
    } catch (e) { /* ignore */ }
    return 'client-' + Math.random().toString(36).slice(2) + Date.now().toString(36);
  }

  // ------------------------------------------------------------------------
  // Icons
  // ------------------------------------------------------------------------

  const ICONS = {
    ticket: '<path d="M3 9V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2.5 2.5 0 0 0 0 6v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2.5 2.5 0 0 0 0-6Z"/><path d="M14.5 5v3M14.5 11v2M14.5 16v3"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/>',
    queue: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    layers: '<path d="m12 3 9 4.5-9 4.5-9-4.5L12 3Z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/>',
    activity: '<path d="M3 12h4l2.5-7 5 14 2.5-7H21"/>',
    dashboard: '<rect x="3" y="3" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
    pin: '<path d="M20 10c0 5.5-8 12-8 12S4 15.5 4 10a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="2.6"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    check: '<path d="m4.5 12.5 5 5L20 7"/>',
    x: '<path d="m6 6 12 12M18 6 6 18"/>',
    alert: '<path d="M10.3 3.9 2.4 18a1.8 1.8 0 0 0 1.6 2.6h16a1.8 1.8 0 0 0 1.6-2.6L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    checkin: '<path d="M9 12l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h8"/>',
    door: '<path d="M4 21V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v16"/><path d="M2 21h20"/><path d="M14 12h.01"/>',
    download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
    print: '<path d="M6 9V3h12v6"/><rect x="4" y="9" width="16" height="8" rx="2"/><path d="M6 14h12v7H6z"/>',
    sparkles: '<path d="M12 3c.4 3.2 2.8 5.6 6 6-3.2.4-5.6 2.8-6 6-.4-3.2-2.8-5.6-6-6 3.2-.4 5.6-2.8 6-6Z"/><path d="M19 14c.2 1.6 1.4 2.8 3 3-1.6.2-2.8 1.4-3 3-.2-1.6-1.4-2.8-3-3 1.6-.2 2.8-1.4 3-3Z"/>',
    card: '<rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M2.5 10h19"/><path d="M6.5 15h4"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    refresh: '<path d="M20.5 8A8.5 8.5 0 1 0 21 13"/><path d="M21 3v5h-5"/>',
    restore: '<path d="M3 12a9 9 0 1 0 2.8-6.5L3 8"/><path d="M3 3v5h5"/>',
    leave: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    shield: '<path d="M12 3 4.5 6v6c0 4.6 3.2 7.8 7.5 9 4.3-1.2 7.5-4.4 7.5-9V6L12 3Z"/><path d="m9 12 2 2 4-4"/>',
    arrow: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
  };

  function icon(name) {
    const body = ICONS[name] || ICONS.activity;
    return `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  }

  function barcodeSvg(seed) {
    let h = 2166136261 >>> 0;
    const str = String(seed);
    for (let i = 0; i < str.length; i += 1) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    const bars = [];
    let x = 0;
    while (x < 140) {
      h ^= h << 13; h >>>= 0;
      h ^= h >>> 17;
      h ^= h << 5; h >>>= 0;
      const w = 1 + (h % 3);
      const gap = 1 + ((h >>> 4) % 2);
      if (x + w > 140) break;
      bars.push(`<rect x="${x}" y="0" width="${w}" height="44"/>`);
      x += w + gap;
    }
    return `<svg class="barcode-svg" viewBox="0 0 140 44" preserveAspectRatio="none" aria-hidden="true" fill="currentColor">${bars.join('')}</svg>`;
  }

  function mixHex(a, b, t) {
    const pa = [parseInt(a.slice(1, 3), 16), parseInt(a.slice(3, 5), 16), parseInt(a.slice(5, 7), 16)];
    const pb = [parseInt(b.slice(1, 3), 16), parseInt(b.slice(3, 5), 16), parseInt(b.slice(5, 7), 16)];
    const c = pa.map((v, i) => Math.round(v + (pb[i] - v) * t));
    return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
  }

  // ------------------------------------------------------------------------
  // State
  // ------------------------------------------------------------------------

  const state = {
    event: null,
    dashboard: null,
    seats: null,
    route: 'book',
    selectedSeatNo: null,
    pendingSeatNo: null,
    promo: null,
    bookingSubmitting: false,
    checkoutMode: null,
    clientId: makeClientId(),
    live: { connected: false, revision: -1 },
    tickets: { q: '', status: 'all', data: null, seq: 0 },
    waitlist: null,
    waitlistJustAdded: null,
    stack: null,
    history: { action: 'all', q: '', data: null, seq: 0 },
    openTicketId: null,
    openTicketDetail: null,
    refreshTimer: null,
    coreSeq: 0,
    bound: false,
  };

  // ------------------------------------------------------------------------
  // API client
  // ------------------------------------------------------------------------

  class ApiError extends Error {
    constructor(code, message, status, details) {
      super(message);
      this.name = 'ApiError';
      this.code = code || 'API_ERROR';
      this.status = status || 0;
      this.details = details || {};
    }
  }

  async function api(path, options = {}) {
    const { method = 'GET', body } = options;
    const headers = { 'X-Client-Id': state.clientId };
    if (window.BookmarkdLocal && typeof window.BookmarkdLocal.request === 'function') {
      try {
        return await window.BookmarkdLocal.request(path, { method, body, headers });
      } catch (err) {
        throw new ApiError(
          (err && err.code) || 'API_ERROR',
          (err && err.message) || 'Request failed.',
          (err && err.status) || 0,
          (err && err.details) || {},
        );
      }
    }
    let payload;
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      payload = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, { method, headers, body: payload, cache: 'no-store' });
    } catch (err) {
      throw new ApiError(
        'NETWORK_ERROR',
        'Cannot reach the box office server. Check that it is running and try again.',
        0,
      );
    }
    let data = null;
    const text = await res.text();
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = null; }
    }
    if (!res.ok) {
      const apiErr = data && data.error ? data.error : {};
      throw new ApiError(
        apiErr.code || `HTTP_${res.status}`,
        apiErr.message || `Request failed (HTTP ${res.status}).`,
        res.status,
        apiErr,
      );
    }
    return data;
  }

  // ------------------------------------------------------------------------
  // Toasts
  // ------------------------------------------------------------------------

  function toast(message, type = 'success', options = {}) {
    const root = $('#toast-root');
    if (!root) return;
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    const ico = type === 'error' ? 'alert' : type === 'info' ? 'info' : 'check';
    el.innerHTML = `
      <span class="toast-ico">${icon(ico)}</span>
      <div class="toast-text">
        ${options.title ? `<strong>${esc(options.title)}</strong>` : ''}
        <span>${esc(message)}</span>
      </div>
      <button type="button" class="toast-close" aria-label="Dismiss notification">${icon('x')}</button>`;
    const remove = () => {
      if (!el.isConnected) return;
      el.classList.add('out');
      setTimeout(() => el.remove(), 240);
    };
    el.querySelector('.toast-close').addEventListener('click', remove);
    root.appendChild(el);
    while (root.children.length > 4) root.firstElementChild.remove();
    setTimeout(remove, type === 'error' ? 6500 : 4500);
  }

  // ------------------------------------------------------------------------
  // Modals & confirmations
  // ------------------------------------------------------------------------

  let activeModal = null;

  function openModal(innerHtml, className = '') {
    closeModal();
    const root = $('#modal-root');
    const previousFocus = document.activeElement;
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    overlay.innerHTML = `<div class="modal ${className}" role="dialog" aria-modal="true" aria-labelledby="modal-title">${innerHtml}</div>`;
    root.appendChild(overlay);
    overlay.addEventListener('mousedown', (event) => {
      if (event.target === overlay) closeModal();
    });
    document.body.classList.add('modal-open');
    activeModal = { overlay, previousFocus };
    const modal = overlay.querySelector('.modal');
    const focusTarget = modal.querySelector('[data-autofocus]') || modal.querySelector('button, a[href], input');
    if (focusTarget) setTimeout(() => focusTarget.focus({ preventScroll: true }), 30);
    return modal;
  }

  function closeModal() {
    const root = $('#modal-root');
    if (!root) return;
    const previousFocus = activeModal ? activeModal.previousFocus : null;
    activeModal = null;
    state.openTicketId = null;
    state.openTicketDetail = null;
    root.innerHTML = '';
    if (!document.querySelector('.confirm-layer')) document.body.classList.remove('modal-open');
    if (previousFocus && typeof previousFocus.focus === 'function' && document.contains(previousFocus)) {
      try { previousFocus.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
  }

  function confirmDialog(options) {
    const {
      title,
      bodyHtml,
      confirmLabel = 'Confirm',
      cancelLabel = 'Never mind',
      danger = true,
      requireText = null,
    } = options;
    return new Promise((resolve) => {
      const layer = document.createElement('div');
      layer.className = 'modal-overlay confirm-layer';
      layer.innerHTML = `
        <div class="modal modal-sm" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
          <div class="confirm-icon ${danger ? 'danger' : ''}">${icon(danger ? 'alert' : 'info')}</div>
          <h3 class="modal-title" id="confirm-title">${esc(title)}</h3>
          <div class="confirm-body">${bodyHtml}</div>
          ${requireText ? `<label class="field" style="margin-top:14px"><span>Type <strong>${esc(requireText)}</strong> to confirm</span><input type="text" id="confirm-text-input" autocomplete="off" spellcheck="false" data-autofocus></label>` : ''}
          <div class="confirm-actions">
            <button type="button" class="btn btn-ghost" data-confirm-cancel>${esc(cancelLabel)}</button>
            <button type="button" class="btn ${danger ? 'btn-danger-solid' : 'btn-primary'}" data-confirm-ok ${requireText ? 'disabled' : ''} data-autofocus>${esc(confirmLabel)}</button>
          </div>
        </div>`;
      $('#modal-root').appendChild(layer);
      document.body.classList.add('modal-open');
      const okBtn = layer.querySelector('[data-confirm-ok]');
      const textInput = layer.querySelector('#confirm-text-input');
      let done = false;
      const finish = (value) => {
        if (done) return;
        done = true;
        layer.remove();
        document.removeEventListener('keydown', onKey, true);
        if (!document.querySelector('.modal-overlay')) document.body.classList.remove('modal-open');
        resolve(value);
      };
      const onKey = (event) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          finish(false);
        } else if (event.key === 'Enter' && requireText && document.activeElement === textInput && !okBtn.disabled) {
          event.preventDefault();
          finish(true);
        }
      };
      document.addEventListener('keydown', onKey, true);
      layer.addEventListener('mousedown', (event) => {
        if (event.target === layer) finish(false);
      });
      layer.querySelector('[data-confirm-cancel]').addEventListener('click', () => finish(false));
      okBtn.addEventListener('click', () => {
        if (!okBtn.disabled) finish(true);
      });
      if (textInput) {
        textInput.addEventListener('input', () => {
          okBtn.disabled = textInput.value.trim() !== requireText;
        });
      }
      setTimeout(() => {
        const target = textInput || okBtn;
        try { target.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
      }, 30);
    });
  }

  function printTicket() {
    document.body.classList.add('printing-ticket');
    const cleanup = () => {
      document.body.classList.remove('printing-ticket');
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    setTimeout(() => {
      try { window.print(); } catch (e) { /* ignore */ }
      setTimeout(cleanup, 1200);
    }, 60);
  }

  // ------------------------------------------------------------------------
  // Routing
  // ------------------------------------------------------------------------

  function currentRoute() {
    const raw = (location.hash || '').replace(/^#\/?/, '').split('?')[0].toLowerCase();
    return ROUTES.includes(raw) ? raw : 'book';
  }

  function navigate(route) {
    if (!ROUTES.includes(route)) route = 'book';
    if (location.hash === `#/${route}`) {
      onRouteChange();
    } else {
      location.hash = `#/${route}`;
    }
  }

  function updateNavActive() {
    $$('.nav-link').forEach((link) => {
      const active = link.dataset.route === state.route;
      link.classList.toggle('active', active);
      if (active) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
  }

  async function onRouteChange() {
    const route = currentRoute();
    state.route = route;
    updateNavActive();
    closeModal();
    window.scrollTo(0, 0);
    renderCurrentView();
    try {
      await Promise.all([refreshCore(), loadRouteData(route)]);
    } catch (err) {
      if (!state.dashboard) {
        renderFatalError(err);
      } else {
        toast(err.message || 'Could not refresh the box office.', 'error');
      }
    }
  }

  function renderCurrentView() {
    if (!state.event) return;
    switch (state.route) {
      case 'tickets': renderTicketsView(); break;
      case 'waitlist': renderWaitlistView(); break;
      case 'restore': renderRestoreView(); break;
      case 'activity': renderActivityView(); break;
      case 'dashboard': renderDashboardView(); break;
      default: renderBookView();
    }
  }

  // ------------------------------------------------------------------------
  // Data refresh & live stream
  // ------------------------------------------------------------------------

  async function refreshCore() {
    const seq = ++state.coreSeq;
    const [dashboard, seats] = await Promise.all([api('/api/dashboard'), api('/api/seats')]);
    if (seq !== state.coreSeq) return;
    state.dashboard = dashboard;
    state.seats = seats;
    if (state.pendingSeatNo != null && state.route === 'book') {
      const seat = seats.seats.find((s) => s.seat_no === state.pendingSeatNo && s.status === 'available');
      if (seat) state.selectedSeatNo = seat.seat_no;
      state.pendingSeatNo = null;
    }
    updateNavBadges();
    updateHero();
    if (state.route === 'book') {
      updateSeatMap();
      syncCheckout();
    }
    if (state.route === 'dashboard') updateDashboard();
    if (state.route === 'waitlist' && state.waitlist) renderWaitlist();
  }

  async function loadRouteData(route) {
    if (route === 'tickets') return loadTickets();
    if (route === 'waitlist') {
      state.waitlist = await api('/api/waitlist');
      if (state.route === 'waitlist') renderWaitlist();
      return null;
    }
    if (route === 'restore') {
      state.stack = await api('/api/stack');
      if (state.route === 'restore') renderStack();
      return null;
    }
    if (route === 'activity') return loadHistory();
    return null;
  }

  async function refreshAll() {
    if (!state.event) return;
    const jobs = [refreshCore()];
    if (state.route !== 'book') jobs.push(loadRouteData(state.route));
    if (state.openTicketId != null) jobs.push(refreshOpenTicketModal());
    await Promise.allSettled(jobs);
  }

  function scheduleRefresh() {
    clearTimeout(state.refreshTimer);
    state.refreshTimer = setTimeout(() => {
      refreshAll();
    }, 140);
  }

  function setLive(connected) {
    state.live.connected = connected;
    const pill = $('#live-pill');
    const text = $('#live-text');
    if (!pill || !text) return;
    pill.classList.toggle('offline', !connected);
    text.textContent = connected ? 'Live' : 'Reconnecting…';
    pill.title = connected
      ? 'Real-time updates are on — changes in other tabs appear instantly'
      : 'Live updates are disconnected. Trying to reconnect…';
  }

  function initLiveStream() {
    if (window.BookmarkdLocal && typeof window.BookmarkdLocal.subscribe === 'function') {
      setLive(true);
      window.BookmarkdLocal.subscribe((payload) => {
        if (!payload) return;
        const revision = Number(payload.revision);
        if (Number.isFinite(revision)) state.live.revision = revision;
        if (payload.client_id && payload.client_id === state.clientId) return;
        if (payload.message) toast(payload.message, 'info', { title: 'Live update' });
        scheduleRefresh();
      });
      return;
    }
    if (typeof window.EventSource === 'undefined') {
      setLive(false);
      const text = $('#live-text');
      if (text) text.textContent = 'Offline';
      return;
    }
    const source = new EventSource('/api/stream');
    source.addEventListener('open', () => setLive(true));
    source.addEventListener('hello', (event) => {
      setLive(true);
      let payload = {};
      try { payload = JSON.parse(event.data); } catch (e) { return; }
      const revision = Number(payload.revision);
      const hadRevision = state.live.revision >= 0;
      if (Number.isFinite(revision)) state.live.revision = revision;
      if (hadRevision) scheduleRefresh();
    });
    source.addEventListener('update', (event) => {
      let payload;
      try { payload = JSON.parse(event.data); } catch (e) { return; }
      const revision = Number(payload.revision);
      if (Number.isFinite(revision) && revision === state.live.revision) return;
      if (Number.isFinite(revision)) state.live.revision = revision;
      setLive(true);
      if (payload.client_id && payload.client_id === state.clientId) {
        // This tab already refreshed after its own action.
        return;
      }
      if (payload.message) {
        toast(payload.message, 'info', { title: 'Live update' });
      }
      scheduleRefresh();
    });
    source.addEventListener('error', () => {
      setLive(false);
    });
  }

  function tickCountdown() {
    const container = $('#countdown');
    if (!container || !state.event) return;
    const target = new Date(state.event.date).getTime();
    let diff = Math.max(0, target - Date.now());
    const days = Math.floor(diff / 86400000); diff -= days * 86400000;
    const hours = Math.floor(diff / 3600000); diff -= hours * 3600000;
    const minutes = Math.floor(diff / 60000); diff -= minutes * 60000;
    const seconds = Math.floor(diff / 1000);
    container.innerHTML = [
      ['Days', days], ['Hours', hours], ['Minutes', minutes], ['Seconds', seconds],
    ].map(([label, value]) => (
      `<div class="cd-cell"><div class="cd-num">${value >= 0 ? pad2(value) : '00'}</div><div class="cd-label">${label}</div></div>`
    )).join('');
  }

  function startCountdown() {
    tickCountdown();
    setInterval(tickCountdown, 1000);
  }

  function refreshAgoLabels() {
    $$('[data-ago]').forEach((el) => {
      el.textContent = timeAgo(el.dataset.ago);
    });
  }

  function updateNavBadges() {
    if (!state.dashboard) return;
    const setBadge = (id, value) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = String(value);
      el.classList.toggle('has-items', Number(value) > 0);
    };
    setBadge('nav-waitlist', state.dashboard.waitlist.waiting);
    setBadge('nav-stack', state.dashboard.stack.depth);
    const issuedChip = $('#tickets-count-chip');
    if (issuedChip) {
      issuedChip.textContent = `${state.dashboard.tickets.issued_total} issued`;
    }
  }

  function updateHero() {
    if (!state.dashboard || !state.event) return;
    const dashboard = state.dashboard;
    const availableEl = $('#hero-seats-left');
    if (availableEl) availableEl.textContent = String(dashboard.seats.available);
    const barEl = $('#hero-seat-bar');
    if (barEl) barEl.style.width = `${(dashboard.seats.available / dashboard.seats.total) * 100}%`;
    const fromEl = $('#hero-from');
    if (fromEl) {
      const prices = state.event.tiers.map((tier) => Number(tier.price));
      fromEl.textContent = price(Math.min(...prices));
    }
    const waitlistEl = $('#hero-waitlist');
    if (waitlistEl) waitlistEl.innerHTML = `${dashboard.waitlist.waiting}<small> / ${dashboard.waitlist.capacity}</small>`;
  }

  // ------------------------------------------------------------------------
  // Booking view
  // ------------------------------------------------------------------------

  function heroTitleHtml() {
    const words = String(state.event.title || 'KALEIDO').trim().split(/\s+/);
    if (words.length === 1) return `<span class="accent">${esc(words[0])}</span>`;
    const first = words[0];
    const rest = words.slice(1).join(' ');
    return `${esc(first)} <span class="accent">${esc(rest)}</span>`;
  }

  function renderBookView() {
    const event = state.event;
    const app = $('#app');
    app.innerHTML = `
      <section class="view view-book">
        <div class="hero">
          <div class="hero-copy">
            <div class="hero-eyebrow"><span class="pulse-dot"></span>${esc(event.tagline)}</div>
            <h1 class="hero-title">${heroTitleHtml()}</h1>
            <div class="hero-meta">
              <span>${icon('calendar')}${esc(event.date_label)}</span>
              <span>${icon('pin')}${esc(event.venue)} · ${esc(event.city)}</span>
            </div>
            <div class="countdown" id="countdown" aria-label="Countdown to the show"></div>
          </div>
          <div class="hero-stats" id="hero-stats">
            <div class="hero-stat">
              <div class="hero-stat-value" id="hero-seats-left">—</div>
              <span class="hero-stat-label">Seats left</span>
              <div class="hero-stat-bar"><span id="hero-seat-bar" style="width:100%"></span></div>
            </div>
            <div class="hero-stat">
              <div class="hero-stat-value" id="hero-from">—</div>
              <span class="hero-stat-label">Tickets from</span>
            </div>
            <div class="hero-stat">
              <div class="hero-stat-value" id="hero-waitlist">—</div>
              <span class="hero-stat-label">On waitlist</span>
            </div>
          </div>
        </div>

        <div class="book-layout">
          <section class="card seat-card">
            <div class="card-head">
              <div>
                <h2 class="card-title">Pick your seat</h2>
                <p class="card-sub">Tap a seat to choose it, or let us assign the next best available seat.</p>
              </div>
              <div class="legend" aria-label="Seat map legend">
                <span class="legend-item"><i class="legend-swatch sw-available"></i>Available</span>
                <span class="legend-item"><i class="legend-swatch sw-selected"></i>Selected</span>
                <span class="legend-item"><i class="legend-swatch sw-taken"></i>Taken</span>
              </div>
            </div>
            <div class="stage-wrap">
              <div class="stage-glow" aria-hidden="true"></div>
              <div class="stage" aria-hidden="true">Stage</div>
            </div>
            <div class="seat-map" id="seat-map" role="group" aria-label="Seat map">
              <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
            </div>
            <div class="seat-footer">
              <div class="tier-legend" id="tier-legend"></div>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-best-seat">${icon('sparkles')} Auto-assign best seat</button>
            </div>
            <div class="seat-perks">
              <div class="seat-perk">
                <span class="perk-icon">${icon('ticket')}</span>
                <div class="perk-copy"><strong>Instant e-ticket</strong><span>Print it or add it to your calendar</span></div>
              </div>
              <div class="seat-perk">
                <span class="perk-icon">${icon('restore')}</span>
                <div class="perk-copy"><strong>Free cancellation</strong><span>Cancel before check-in, restore anytime</span></div>
              </div>
              <div class="seat-perk">
                <span class="perk-icon">${icon('queue')}</span>
                <div class="perk-copy"><strong>Auto waitlist</strong><span>First in line is promoted automatically</span></div>
              </div>
            </div>
          </section>

          <aside class="card checkout-card" id="checkout-card">
            <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
          </aside>
        </div>
      </section>`;

    renderTierLegend();
    $('#seat-map').addEventListener('click', (event) => {
      const button = event.target.closest('.seat');
      if (!button || button.disabled) return;
      handleSeatClick(Number(button.dataset.seat));
    });
    $('#btn-best-seat').addEventListener('click', () => {
      if (state.seats && state.seats.summary.available === 0) {
        navigate('waitlist');
        return;
      }
      state.selectedSeatNo = null;
      applySeatSelectionDom();
      updateCheckoutDynamic();
    });
    $('#checkout-card').addEventListener('click', handleCheckoutClick);
    $('#checkout-card').addEventListener('submit', handleBookingSubmit);
    $('#checkout-card').addEventListener('input', handleCheckoutInput);
    $('#checkout-card').addEventListener('keydown', handleCheckoutKeydown);

    tickCountdown();
    updateHero();
    if (state.seats) updateSeatMap();
    syncCheckout(state.checkoutMode !== null ? false : true);
  }

  function renderTierLegend() {
    const holder = $('#tier-legend');
    if (!holder || !state.event) return;
    holder.innerHTML = state.event.tiers.map((tier) => (
      `<span class="tier-key ${TIER_CLASS[tier.name] || ''}"><i class="tier-dot"></i>${esc(tier.name)} · ${price(tier.price)}</span>`
    )).join('');
  }

  function currentAutoSeat() {
    if (!state.seats) return null;
    return state.seats.seats.find((seat) => seat.status === 'available') || null;
  }

  function getPreviewSeat() {
    if (!state.seats) return null;
    if (state.selectedSeatNo != null) {
      const chosen = state.seats.seats.find(
        (seat) => seat.seat_no === state.selectedSeatNo && seat.status === 'available',
      );
      if (chosen) return chosen;
    }
    return currentAutoSeat();
  }

  function updateSeatMap() {
    const map = $('#seat-map');
    if (!map || !state.seats || !state.event) return;

    if (state.selectedSeatNo != null) {
      const chosen = state.seats.seats.find((seat) => seat.seat_no === state.selectedSeatNo);
      if (!chosen || chosen.status !== 'available') {
        const label = chosen ? chosen.seat_label : 'Your seat';
        state.selectedSeatNo = null;
        toast(`${label} was just taken — choose another seat.`, 'info');
      }
    }

    const activeSeat = document.activeElement && document.activeElement.closest
      ? document.activeElement.closest('.seat')
      : null;
    const activeSeatNo = activeSeat ? activeSeat.dataset.seat : null;

    const rows = state.event.rows.map((row) => {
      const seats = state.seats.seats.filter((seat) => seat.row === row.row);
      const seatButtons = [];
      seats.forEach((seat, index) => {
        if (index === 2) seatButtons.push('<span class="aisle" aria-hidden="true"></span>');
        const selected = state.selectedSeatNo === seat.seat_no;
        const taken = seat.status !== 'available';
        const classes = ['seat', TIER_CLASS[seat.tier] || '', selected ? 'selected' : '', taken ? 'occupied' : '']
          .filter(Boolean).join(' ');
        const tip = taken
          ? `${seat.seat_label} · Taken`
          : `${seat.seat_label} · ${seat.tier} · ${price(seat.price)}`;
        const stateLabel = taken ? 'taken' : selected ? 'selected' : 'available';
        seatButtons.push(`
          <button type="button" class="${classes}" data-seat="${seat.seat_no}"
            data-tip="${esc(tip)}"
            aria-label="Seat ${esc(seat.seat_label)}, ${esc(seat.tier)}, ${price(seat.price)}, ${stateLabel}"
            aria-pressed="${selected ? 'true' : 'false'}" ${taken ? 'disabled' : ''}>${seat.col}</button>`);
      });
      return `
        <div class="seat-row">
          <div class="row-label">
            <span class="row-letter">${esc(row.row)}</span>
            <span class="row-tier">${esc(row.tier)}<span class="row-price"> · ${price(row.price)}</span></span>
          </div>
          <div class="row-seats">${seatButtons.join('')}</div>
        </div>`;
    });
    map.innerHTML = rows.join('');

    if (activeSeatNo) {
      const restore = map.querySelector(`.seat[data-seat="${activeSeatNo}"]:not(:disabled)`);
      if (restore) restore.focus({ preventScroll: true });
    }
    updateBestSeatButton();
  }

  function updateBestSeatButton() {
    const button = $('#btn-best-seat');
    if (!button || !state.seats) return;
    if (state.seats.summary.available === 0) {
      button.disabled = false;
      button.classList.remove('active-auto');
      button.innerHTML = `${icon('queue')} Join the waiting list`;
      return;
    }
    button.disabled = false;
    if (state.selectedSeatNo == null) {
      button.classList.add('active-auto');
      button.innerHTML = `${icon('check')} Auto-assign active`;
    } else {
      button.classList.remove('active-auto');
      button.innerHTML = `${icon('sparkles')} Auto-assign best seat`;
    }
  }

  function applySeatSelectionDom() {
    if (!state.seats) return;
    $$('#seat-map .seat').forEach((button) => {
      const seatNo = Number(button.dataset.seat);
      const selected = state.selectedSeatNo === seatNo;
      const seat = state.seats.seats.find((s) => s.seat_no === seatNo);
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', selected ? 'true' : 'false');
      if (seat && seat.status === 'available') {
        button.setAttribute(
          'aria-label',
          `Seat ${seat.seat_label}, ${seat.tier}, ${price(seat.price)}, ${selected ? 'selected' : 'available'}`,
        );
      }
    });
    updateBestSeatButton();
  }

  function handleSeatClick(seatNo) {
    const seat = state.seats && state.seats.seats.find((s) => s.seat_no === seatNo);
    if (!seat || seat.status !== 'available') return;
    state.selectedSeatNo = state.selectedSeatNo === seatNo ? null : seatNo;
    const banner = $('#booking-error');
    if (banner) { banner.textContent = ''; banner.classList.remove('show'); }
    applySeatSelectionDom();
    updateCheckoutDynamic();
  }

  function syncCheckout(force = false) {
    const holder = $('#checkout-card');
    if (!holder || !state.seats || !state.dashboard || !state.event) return;
    const available = state.seats.summary.available;
    const soldOut = available <= 0;
    const mode = soldOut ? 'soldout' : 'form';

    if (!force && state.checkoutMode === mode && holder.querySelector('.booking-form, .soldout-panel')) {
      if (soldOut) updateSoldOutPanel();
      else updateCheckoutDynamic();
      return;
    }
    state.checkoutMode = mode;

    if (soldOut) {
      holder.innerHTML = `
        <div class="card-head">
          <h2 class="card-title">Your booking</h2>
          <span class="chip status-soldout">Sold out</span>
        </div>
        <div class="soldout-panel">
          <div class="soldout-icon">${icon('ticket')}</div>
          <h3>Every seat is taken</h3>
          <p>All ${state.seats.summary.total} seats are currently booked. Join the waiting list — the first person in line is promoted automatically the moment a seat opens.</p>
          <button type="button" class="btn btn-primary btn-lg" data-action="goto-waitlist" id="soldout-cta">${icon('queue')} Join the waiting list</button>
          <p class="fineprint" id="soldout-note" style="justify-content:center; margin-top:12px"></p>
        </div>`;
      updateSoldOutPanel();
      return;
    }

    holder.innerHTML = `
      <div class="card-head">
        <h2 class="card-title">Your booking</h2>
        <span class="avail-note" id="checkout-avail">${available} seats left</span>
      </div>
      <div class="selection-box" id="selection-box"></div>
      <form class="booking-form" id="booking-form" novalidate>
        <div class="form-banner" id="booking-error" role="alert"></div>
        <div class="field-row">
          <label class="field"><span>Full name</span>
            <input type="text" name="name" id="bk-name" maxlength="60" autocomplete="name" placeholder="Maya Chen">
            <span class="field-error"></span>
          </label>
          <label class="field"><span>Age</span>
            <input type="number" name="age" id="bk-age" min="1" max="120" step="1" inputmode="numeric" placeholder="24">
            <span class="field-error"></span>
          </label>
        </div>
        <label class="field"><span>Email</span>
          <input type="email" name="email" id="bk-email" maxlength="120" autocomplete="email" placeholder="you@example.com">
          <span class="field-error"></span>
        </label>
        <label class="field"><span>Phone <em>optional</em></span>
          <input type="tel" name="phone" id="bk-phone" maxlength="20" autocomplete="tel" placeholder="+1 555 010 2030">
          <span class="field-error"></span>
        </label>
        <div class="promo-block">
          <div class="promo-row">
            <label class="field"><span>Promo code</span>
              <input type="text" name="promo" id="promo-input" maxlength="20" autocomplete="off" spellcheck="false" placeholder="Add a code" >
            </label>
            <button type="button" class="btn btn-ghost" data-action="apply-promo">Apply</button>
          </div>
          <div class="field-error" id="promo-error" role="alert"></div>
          <div class="promo-chips" id="promo-chips"></div>
        </div>
        <div class="price-box" id="price-box"></div>
        <button type="submit" class="btn btn-primary btn-lg" id="btn-confirm">${icon('ticket')} Confirm booking</button>
        <p class="fineprint">${icon('shield')} Demo checkout — no real payment is taken. Free cancellation anytime before check-in.</p>
      </form>`;
    updateCheckoutDynamic();
  }

  function updateSoldOutPanel() {
    if (!state.dashboard) return;
    const wait = state.dashboard.waitlist;
    const full = wait.waiting >= wait.capacity;
    const note = $('#soldout-note');
    if (note) {
      note.textContent = full
        ? `Waiting list is full (${wait.waiting} / ${wait.capacity}) — check back soon.`
        : `${wait.waiting} of ${wait.capacity} waiting-list spots taken.`;
    }
    const button = $('#soldout-cta');
    if (button) {
      button.disabled = false;
      button.innerHTML = full
        ? `${icon('queue')} View waiting list`
        : `${icon('queue')} Join the waiting list`;
    }
  }

  function updateCheckoutDynamic() {
    if (!state.seats || !state.event) return;
    const selectionBox = $('#selection-box');
    if (!selectionBox) return;
    const preview = getPreviewSeat();
    const availNode = $('#checkout-avail');
    if (availNode) {
      const available = state.seats.summary.available;
      availNode.textContent = `${available} of ${state.seats.summary.total} seats left`;
      availNode.classList.toggle('avail-low', available <= 5);
    }
    if (!preview) {
      syncCheckout();
      return;
    }

    const manual = state.selectedSeatNo != null && preview.seat_no === state.selectedSeatNo;
    const tierClass = TIER_CLASS[preview.tier] || '';
    selectionBox.className = `selection-box ${tierClass}`;
    selectionBox.innerHTML = `
      <div class="selection-seat">
        <div class="sel-tile ${tierClass}">
          <strong>${esc(preview.seat_label)}</strong>
          <small>${manual ? 'Your pick' : 'Auto'}</small>
        </div>
        <div class="selection-info">
          <div class="selection-title">
            ${manual ? `Seat ${esc(preview.seat_label)} · Row ${esc(preview.row)}` : 'Best available seat'}
            <span class="chip chip-mini">${esc(preview.tier)}</span>
          </div>
          <div class="selection-sub">
            ${manual
              ? `${esc(preview.tier)} price · ${price(preview.price)}`
              : `We'll assign seat ${esc(preview.seat_label)} when you confirm · ${price(preview.price)}`}
          </div>
        </div>
        ${manual ? `<button type="button" class="icon-btn" data-action="clear-seat" aria-label="Deselect seat and use auto-assign" title="Switch to auto-assign">${icon('x')}</button>` : ''}
      </div>`;

    const base = Number(preview.price) || 0;
    const fee = Number(state.event.fee_per_ticket) || 0;
    const percent = state.promo ? Number(state.promo.percent) : 0;
    const discount = percent ? round2(base * percent / 100) : 0;
    const total = round2(base - discount + fee);
    const priceBox = $('#price-box');
    if (priceBox) {
      priceBox.innerHTML = `
        <div class="price-row"><span class="label">Ticket <em>· ${esc(preview.tier)} · ${esc(preview.seat_label)}</em></span><span class="amount">${price(base)}</span></div>
        <div class="price-row"><span class="label">Booking fee</span><span class="amount">${price(fee)}</span></div>
        ${state.promo ? `<div class="price-row discount"><span class="label">Promo <em>${esc(state.promo.code)} · ${percent}% off</em><button type="button" class="remove-promo" data-action="remove-promo">remove</button></span><span class="amount">−${money(discount)}</span></div>` : ''}
        <div class="price-total"><span class="label">Total</span><span class="amount">${money(total)}</span></div>`;
    }

    const confirm = $('#btn-confirm');
    if (confirm) {
      confirm.disabled = state.bookingSubmitting;
      if (state.bookingSubmitting) {
        confirm.innerHTML = `<span class="spinner" aria-hidden="true"></span> Reserving seat…`;
      } else {
        confirm.innerHTML = `${icon('ticket')} Confirm booking · ${money(total)}`;
      }
    }

    const chips = $('#promo-chips');
    if (chips && state.event) {
      chips.innerHTML = state.event.promos.map((promo) => {
        const active = state.promo && state.promo.code === promo.code;
        return `<button type="button" class="promo-chip ${active ? 'active' : ''}" data-action="promo-chip" data-code="${esc(promo.code)}">${esc(promo.code)} · ${promo.percent}% off</button>`;
      }).join('');
    }

    const promoInput = $('#promo-input');
    if (promoInput && state.promo && promoInput.value.trim().toUpperCase() !== state.promo.code) {
      // Don't overwrite a value the user is actively typing; only reflect code chips.
      if (document.activeElement !== promoInput) promoInput.value = state.promo.code;
    }
  }

  function applyPromoFromInput() {
    const input = $('#promo-input');
    const errorNode = $('#promo-error');
    if (!input || !state.event) return;
    const code = input.value.trim().toUpperCase();
    if (!code) {
      state.promo = null;
      if (errorNode) errorNode.textContent = '';
      updateCheckoutDynamic();
      return;
    }
    const promo = state.event.promos.find((p) => p.code === code);
    if (!promo) {
      state.promo = null;
      if (errorNode) errorNode.textContent = `“${code}” isn't a valid promo code. Try one of the chips below.`;
      updateCheckoutDynamic();
      return;
    }
    state.promo = { code: promo.code, percent: promo.percent };
    input.value = promo.code;
    if (errorNode) errorNode.textContent = '';
    updateCheckoutDynamic();
    toast(`Promo ${promo.code} applied — ${promo.label}.`, 'success');
  }

  function handleCheckoutClick(event) {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    const action = button.dataset.action;
    if (action === 'apply-promo') {
      applyPromoFromInput();
    } else if (action === 'promo-chip') {
      const input = $('#promo-input');
      if (input) input.value = button.dataset.code || '';
      applyPromoFromInput();
    } else if (action === 'remove-promo') {
      state.promo = null;
      const input = $('#promo-input');
      if (input) input.value = '';
      const errorNode = $('#promo-error');
      if (errorNode) errorNode.textContent = '';
      updateCheckoutDynamic();
    } else if (action === 'clear-seat') {
      state.selectedSeatNo = null;
      applySeatSelectionDom();
      updateCheckoutDynamic();
    } else if (action === 'goto-waitlist') {
      navigate('waitlist');
    }
  }

  function handleCheckoutInput(event) {
    const target = event.target;
    if (target.id === 'promo-input') {
      const errorNode = $('#promo-error');
      if (errorNode) errorNode.textContent = '';
      if (state.promo && target.value.trim().toUpperCase() !== state.promo.code) {
        state.promo = null;
        updateCheckoutDynamic();
      }
    }
    const field = target.closest && target.closest('.field');
    if (field) {
      field.classList.remove('invalid');
      const errorNode = field.querySelector('.field-error');
      if (errorNode) errorNode.textContent = '';
    }
  }

  function handleCheckoutKeydown(event) {
    if (event.target.id === 'promo-input' && event.key === 'Enter') {
      event.preventDefault();
      applyPromoFromInput();
    }
  }

  function clearFormErrors(form) {
    if (!form) return;
    $$('.field.invalid', form).forEach((field) => field.classList.remove('invalid'));
    $$('.field-error', form).forEach((node) => { node.textContent = ''; });
    const banner = $('#booking-error');
    if (banner) {
      banner.textContent = '';
      banner.classList.remove('show');
    }
  }

  function showFormErrors(form, errors) {
    if (!form) return;
    let firstInput = null;
    Object.entries(errors).forEach(([field, message]) => {
      const input = form.elements[field];
      if (!input) return;
      const wrapper = input.closest('.field');
      if (!wrapper) return;
      wrapper.classList.add('invalid');
      const errorNode = wrapper.querySelector('.field-error');
      if (errorNode) errorNode.textContent = message;
      if (!firstInput) firstInput = input;
    });
    if (firstInput) {
      try { firstInput.focus({ preventScroll: false }); } catch (e) { /* ignore */ }
    }
  }

  function showBookingBanner(message) {
    const banner = $('#booking-error');
    if (!banner) return;
    banner.textContent = message;
    banner.classList.add('show');
  }

  async function handleBookingSubmit(event) {
    event.preventDefault();
    if (state.bookingSubmitting) return;
    const form = event.target;
    if (!form || form.id !== 'booking-form') return;
    clearFormErrors(form);

    const name = String(form.elements.name.value || '').trim();
    const ageRaw = String(form.elements.age.value || '').trim();
    const age = Number(ageRaw);
    const email = String(form.elements.email.value || '').trim();
    const phone = String(form.elements.phone.value || '').trim();
    const errors = {};
    if (name.length < 2) errors.name = 'Please enter your full name (at least 2 characters).';
    else if (name.length > 60) errors.name = 'Name must be at most 60 characters.';
    if (!ageRaw || !Number.isInteger(age) || age < 1 || age > 120) {
      errors.age = 'Age must be a whole number from 1 to 120.';
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      errors.email = 'Enter a valid email address, e.g. you@example.com.';
    }
    if (phone && (!/^[0-9+()\-.\s]{7,20}$/.test(phone) || (phone.match(/\d/g) || []).length < 7)) {
      errors.phone = 'Enter a valid phone number or leave it blank.';
    }

    const promoInput = $('#promo-input');
    const typedPromo = promoInput ? promoInput.value.trim() : '';
    if (Object.keys(errors).length === 0 && typedPromo
      && (!state.promo || state.promo.code !== typedPromo.toUpperCase())) {
      applyPromoFromInput();
      if (!state.promo) {
        if (promoInput) promoInput.focus();
        return;
      }
    }
    if (Object.keys(errors).length) {
      showFormErrors(form, errors);
      return;
    }

    state.bookingSubmitting = true;
    updateCheckoutDynamic();

    const body = { name, age, email, phone };
    if (state.selectedSeatNo != null) body.seat_no = state.selectedSeatNo;
    if (state.promo) body.promo_code = state.promo.code;

    try {
      const result = await api('/api/tickets', { method: 'POST', body });
      state.selectedSeatNo = null;
      state.promo = null;
      state.bookingSubmitting = false;
      const promoNode = $('#promo-input');
      if (promoNode) promoNode.value = '';
      form.reset();
      clearFormErrors(form);
      await refreshAll();
      openBookingSuccess(result.ticket);
    } catch (err) {
      state.bookingSubmitting = false;
      const field = err.details && err.details.field;
      if (err.code === 'SEAT_TAKEN') {
        state.selectedSeatNo = null;
        await refreshAll().catch(() => {});
        showBookingBanner(err.message);
        toast(err.message, 'error');
      } else if (err.code === 'SOLD_OUT') {
        await refreshAll().catch(() => {});
        toast(err.message, 'error');
      } else if (err.code === 'INVALID_PROMO') {
        state.promo = null;
        const promoError = $('#promo-error');
        if (promoError) promoError.textContent = err.message;
        updateCheckoutDynamic();
        toast(err.message, 'error');
      } else if (field && ['name', 'age', 'email', 'phone'].includes(field)) {
        showFormErrors(form, { [field]: err.message });
      } else if (field === 'promo_code') {
        const promoError = $('#promo-error');
        if (promoError) promoError.textContent = err.message;
        toast(err.message, 'error');
      } else {
        showBookingBanner(err.message);
        toast(err.message, 'error');
      }
      updateCheckoutDynamic();
    }
  }

  // ------------------------------------------------------------------------
  // Ticket rendering
  // ------------------------------------------------------------------------

  function renderTicketStub(ticket) {
    const tierClass = TIER_CLASS[ticket.seat_tier] || TIER_CLASS[ticket.tier] || '';
    const statusClass = `status-${ticket.status}`;
    const statusLabel = STATUS_LABELS[ticket.status] || ticket.status;
    const event = state.event || {};
    return `
      <div class="ticket ${tierClass}">
        <div class="ticket-main">
          <div class="ticket-top">
            <span class="ticket-brand">
              <svg class="brand-spark" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v18l-6-4-6 4V3Z"/></svg>
              Bookmark'd presents
            </span>
            <span class="chip ${statusClass}">${esc(statusLabel)}</span>
          </div>
          <div class="ticket-event">${esc(event.title || 'KALEIDO')}</div>
          <div class="ticket-sub">${esc(event.tagline || 'Live in Concert')}</div>
          <div class="ticket-grid">
            <div><label>Attendee</label><strong>${esc(ticket.name)}</strong></div>
            <div><label>Date</label><strong>${esc(event.date_label || '')}</strong></div>
            <div><label>Venue</label><strong>${esc(event.venue || '')}${event.city ? ' · ' + esc(event.city) : ''}</strong></div>
            <div><label>Ticket</label><strong class="mono">#${esc(ticket.ticket_id)}</strong></div>
          </div>
          <div class="ticket-total">
            <span>Total paid${ticket.promo_code ? ` · ${esc(ticket.promo_code)}` : ''}</span>
            <strong>${money(ticket.total_paid)}</strong>
          </div>
        </div>
        <div class="ticket-stub">
          <span class="stub-label">Admit one</span>
          <span class="stub-seat">${esc(ticket.seat_label)}</span>
          <span class="stub-tier">Row ${esc(ticket.seat_row || '')} · ${esc(ticket.tier)}</span>
          <span class="barcode">${barcodeSvg(`${ticket.ticket_id}-${ticket.seat_label}`)}</span>
          <span class="stub-id">#${esc(ticket.ticket_id)} · ${esc(ticket.seat_label)}</span>
        </div>
        <span class="ticket-notch" aria-hidden="true"></span>
        <span class="ticket-notch notch-bottom" aria-hidden="true"></span>
      </div>`;
  }

  function openBookingSuccess(ticket) {
    const modal = openModal(`
      <div class="modal-head">
        <div>
          <div class="eyebrow">You're going!</div>
          <h3 class="modal-title" id="modal-title">Booking confirmed</h3>
        </div>
        <button type="button" class="icon-btn" data-action="close-modal" aria-label="Close">${icon('x')}</button>
      </div>
      <div class="print-area">${renderTicketStub(ticket)}</div>
      <div class="success-note">${icon('check')}<span>Seat <strong>${esc(ticket.seat_label)}</strong> is locked in for ${esc(ticket.name)} — ticket <strong>#${esc(ticket.ticket_id)}</strong>.</span></div>
      <div class="modal-actions">
        <a class="btn btn-primary" href="/api/tickets/${ticket.ticket_id}/calendar.ics" download>${icon('calendar')} Add to calendar</a>
        <button type="button" class="btn btn-ghost" data-action="print-ticket">${icon('print')} Print ticket</button>
        <button type="button" class="btn btn-ghost" data-action="view-ticket" data-ticket-id="${ticket.ticket_id}">${icon('ticket')} Ticket details</button>
        <button type="button" class="btn btn-ghost" data-action="close-modal">Done</button>
      </div>`);
    bindModalActions(modal, ticket.ticket_id);
  }

  function ticketActionButtons(ticket, detail) {
    const id = ticket.ticket_id;
    const print = `<button type="button" class="btn btn-ghost" data-action="print-ticket">${icon('print')} Print</button>`;
    const calendar = `<a class="btn btn-ghost" href="/api/tickets/${id}/calendar.ics" download>${icon('calendar')} Calendar</a>`;
    if (ticket.status === 'confirmed') {
      return `${print}${calendar}
        <button type="button" class="btn btn-ghost" data-action="checkin-ticket" data-ticket-id="${id}">${icon('checkin')} Check in</button>
        <button type="button" class="btn btn-danger" data-action="cancel-ticket" data-ticket-id="${id}">${icon('x')} Cancel ticket</button>`;
    }
    if (ticket.status === 'checked_in') {
      return `${print}${calendar}<button type="button" class="btn btn-ghost" data-action="close-modal">Close</button>`;
    }
    if (detail && detail.in_stack) {
      return `<button type="button" class="btn btn-primary" data-action="restore-ticket" data-ticket-id="${id}">${icon('restore')} Restore ticket</button>
        <button type="button" class="btn btn-ghost" data-action="close-modal">Close</button>`;
    }
    return `<button type="button" class="btn btn-ghost" data-action="close-modal">Close</button>`;
  }

  function renderTicketDetailModal(detail) {
    const ticket = detail.ticket;
    const statusClass = `status-${ticket.status}`;
    const statusLabel = STATUS_LABELS[ticket.status] || ticket.status;
    const banners = [];
    if (ticket.status === 'checked_in') {
      banners.push(`<div class="info-banner">${icon('checkin')}<div><strong>Checked in${ticket.checked_in_at ? ' · ' + esc(fmtDate(ticket.checked_in_at)) : ''}</strong><span> This guest has been admitted at the door.</span></div></div>`);
    }
    if (ticket.status === 'cancelled' && detail.stack_entry) {
      banners.push(`<div class="info-banner">${icon('layers')}<div><strong>On the restore stack · position #${detail.stack_entry.position_from_top} from the top</strong><span> Restoring reinstates this booking, reverses the ${money(ticket.total_paid)} refund, and reuses the original seat when free (otherwise the next free seat in the same tier).</span></div></div>`);
    }
    if (ticket.promoted_from_waitlist && detail.waitlist_entry) {
      banners.push(`<div class="info-banner">${icon('queue')}<div><strong>Promoted from the waiting list</strong><span> Joined ${esc(fmtDate(detail.waitlist_entry.joined_at))} · promoted automatically when a seat opened.</span></div></div>`);
    }
    const timeline = detail.history && detail.history.length
      ? detail.history.map((entry) => {
        const meta = ACTION_META[entry.action] || { label: entry.action, cls: '', icon: 'activity' };
        return `<div class="tl-entry ${meta.cls}">
          <span class="tl-dot">${icon(meta.icon)}</span>
          <div class="tl-main">
            <div class="tl-action">${esc(meta.label)}</div>
            <div class="tl-detail">${esc(entry.detail || '—')}</div>
          </div>
          <time class="tl-time" title="${esc(fmtFullDate(entry.created_at))}">${esc(timeAgo(entry.created_at))}</time>
        </div>`;
      }).join('')
      : '<p class="muted" style="font-size:12px">No activity recorded yet.</p>';

    const modal = openModal(`
      <div class="modal-head">
        <div>
          <div class="eyebrow">Ticket details</div>
          <h3 class="modal-title" id="modal-title">Ticket #${esc(ticket.ticket_id)} <span class="chip ${statusClass}">${esc(statusLabel)}</span></h3>
        </div>
        <button type="button" class="icon-btn" data-action="close-modal" aria-label="Close">${icon('x')}</button>
      </div>
      <div class="print-area">${renderTicketStub(ticket)}</div>
      ${banners.join('')}
      <div class="modal-actions">${ticketActionButtons(ticket, detail)}</div>
      <div class="detail-section">
        <h4 class="section-title">Ticket journey</h4>
        <div class="mini-timeline">${timeline}</div>
      </div>`);
    state.openTicketId = ticket.ticket_id;
    state.openTicketDetail = detail;
    bindModalActions(modal, ticket.ticket_id);
  }

  async function openTicketDetail(id) {
    const ticketId = Number(id);
    if (!Number.isFinite(ticketId)) return;
    try {
      const detail = await api(`/api/tickets/${ticketId}`);
      renderTicketDetailModal(detail);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function refreshOpenTicketModal() {
    if (state.openTicketId == null) return;
    if (document.querySelector('.confirm-layer')) return;
    const id = state.openTicketId;
    try {
      const detail = await api(`/api/tickets/${id}`);
      if (state.openTicketId === id) renderTicketDetailModal(detail);
    } catch (err) {
      if (err.status === 404) {
        closeModal();
        toast('That ticket no longer exists — the box office may have been reset.', 'info');
      }
    }
  }

  function bindModalActions(modal, ticketId) {
    if (!modal) return;
    modal.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-action]');
      if (!button) return;
      const action = button.dataset.action;
      const id = Number(button.dataset.ticketId || ticketId);
      if (action === 'close-modal') {
        closeModal();
      } else if (action === 'print-ticket') {
        printTicket();
      } else if (action === 'view-ticket') {
        event.preventDefault();
        openTicketDetail(id);
      } else if (action === 'cancel-ticket') {
        await handleCancelTicket(id);
      } else if (action === 'restore-ticket') {
        await handleRestoreTicket(id);
      } else if (action === 'checkin-ticket') {
        await handleCheckinTicket(id);
      }
    });
  }

  async function handleCancelTicket(id) {
    let detail = state.openTicketDetail && state.openTicketDetail.ticket.ticket_id === id
      ? state.openTicketDetail
      : null;
    if (!detail) {
      try { detail = await api(`/api/tickets/${id}`); } catch (err) { toast(err.message, 'error'); return; }
    }
    const ticket = detail.ticket;
    if (ticket.status !== 'confirmed') {
      toast(`Ticket #${id} can't be cancelled in its current state.`, 'error');
      return;
    }
    const confirmed = await confirmDialog({
      title: `Cancel ticket #${id}?`,
      bodyHtml: `<p><strong>${esc(ticket.name)}</strong> · Seat ${esc(ticket.seat_label)} · ${esc(ticket.tier)}</p>
        <p>You'll be refunded <strong>${money(ticket.total_paid)}</strong>. The seat is released immediately and the first person on the waiting list is promoted automatically if there is one.</p>
        <div class="confirm-detail">The cancelled ticket moves to the top of the restore stack. Restoring later reverses the refund and brings the booking back — original seat when free, otherwise the next free seat.</div>`,
      confirmLabel: `Cancel & refund ${money(ticket.total_paid)}`,
      cancelLabel: 'Keep ticket',
      danger: true,
    });
    if (!confirmed) return;
    try {
      const result = await api(`/api/tickets/${id}/cancel`, { method: 'POST' });
      toast(result.message, 'success');
      state.openTicketId = id;
      await refreshAll();
    } catch (err) {
      toast(err.message, 'error');
      await refreshAll().catch(() => {});
    }
  }

  async function handleRestoreTicket(id) {
    try {
      const result = await api(`/api/tickets/${id}/restore`, { method: 'POST' });
      toast(result.message, 'success');
      state.openTicketId = id;
      await refreshAll();
    } catch (err) {
      toast(err.message, 'error');
      await refreshAll().catch(() => {});
    }
  }

  async function handleCheckinTicket(id) {
    const confirmed = await confirmDialog({
      title: `Check in ticket #${id}?`,
      bodyHtml: '<p>This marks the ticket as used at the door. Checked-in tickets can no longer be cancelled or restored.</p>',
      confirmLabel: 'Check in guest',
      cancelLabel: 'Not yet',
      danger: false,
    });
    if (!confirmed) return;
    try {
      const result = await api(`/api/tickets/${id}/checkin`, { method: 'POST' });
      toast(result.message, 'success');
      state.openTicketId = id;
      await refreshAll();
    } catch (err) {
      toast(err.message, 'error');
      await refreshAll().catch(() => {});
    }
  }

  // ------------------------------------------------------------------------
  // Tickets view
  // ------------------------------------------------------------------------

  function renderTicketsView() {
    $('#app').innerHTML = `
      <section class="view view-tickets">
        <div class="view-head">
          <div>
            <div class="eyebrow">Bookings</div>
            <h1>My tickets</h1>
            <p class="lede">Look up any booking by ticket ID, name, email, phone or seat. Every ticket carries its full journey.</p>
          </div>
          <span class="chip" id="tickets-count-chip">${state.dashboard ? `${state.dashboard.tickets.issued_total} issued` : 'Loading…'}</span>
        </div>
        <div class="card toolbar-card">
          <div class="search-box">
            ${icon('search')}
            <input type="search" id="ticket-search" placeholder="Search ticket ID, name, email, phone or seat (e.g. A3)…" autocomplete="off" maxlength="100" aria-label="Search tickets" value="${esc(state.tickets.q)}">
          </div>
          <div class="segmented" id="ticket-status-tabs" role="group" aria-label="Filter tickets by status">
            ${[['all', 'All'], ['active', 'Active'], ['confirmed', 'Confirmed'], ['checked_in', 'Checked in'], ['cancelled', 'Cancelled']]
              .map(([value, label]) => `<button type="button" data-status="${value}" class="${state.tickets.status === value ? 'active' : ''}">${label}</button>`).join('')}
          </div>
        </div>
        <div class="list-summary" id="tickets-summary"></div>
        <div class="tickets-grid" id="tickets-list">
          <div class="loading-block" style="grid-column:1/-1"><span class="spinner-lg" aria-hidden="true"></span></div>
        </div>
      </section>`;

    const search = $('#ticket-search');
    search.addEventListener('input', debounce(() => {
      state.tickets.q = search.value;
      loadTickets();
    }, 220));
    $('#ticket-status-tabs').addEventListener('click', (event) => {
      const button = event.target.closest('[data-status]');
      if (!button) return;
      state.tickets.status = button.dataset.status;
      $$('#ticket-status-tabs button').forEach((tab) => tab.classList.toggle('active', tab === button));
      loadTickets();
    });
    $('#tickets-list').addEventListener('click', (event) => {
      const ticketBtn = event.target.closest('[data-ticket-id]');
      if (ticketBtn) { openTicketDetail(Number(ticketBtn.dataset.ticketId)); return; }
      if (event.target.closest('[data-goto-book]')) { navigate('book'); return; }
      if (event.target.closest('[data-clear-filters]')) {
        state.tickets.q = '';
        state.tickets.status = 'all';
        renderTicketsView();
        loadTickets();
      }
    });
    if (state.tickets.data) renderTickets();
  }

  async function loadTickets() {
    const seq = ++state.tickets.seq;
    const params = new URLSearchParams();
    if (state.tickets.q.trim()) params.set('q', state.tickets.q.trim());
    if (state.tickets.status !== 'all') params.set('status', state.tickets.status);
    params.set('limit', '200');
    try {
      const data = await api(`/api/tickets?${params.toString()}`);
      if (seq !== state.tickets.seq) return;
      state.tickets.data = data;
      if (state.route === 'tickets') renderTickets();
    } catch (err) {
      if (seq !== state.tickets.seq) return;
      toast(err.message, 'error');
    }
  }

  function ticketCardHtml(ticket) {
    const tierClass = TIER_CLASS[ticket.seat_tier] || TIER_CLASS[ticket.tier] || '';
    const statusClass = `status-${ticket.status}`;
    return `
      <button type="button" class="ticket-card ${ticket.status === 'cancelled' ? 'is-cancelled' : ''}" data-ticket-id="${ticket.ticket_id}" aria-label="View ticket #${ticket.ticket_id} for ${esc(ticket.name)}">
        <span class="ticket-seat-tile ${tierClass}">
          <strong>${esc(ticket.seat_label)}</strong>
          <small>${esc(ticket.tier)}</small>
        </span>
        <span class="ticket-info">
          <span class="ticket-title-row">
            <span class="ticket-name">${esc(ticket.name)}</span>
            <span class="chip ${statusClass}">${esc(STATUS_LABELS[ticket.status] || ticket.status)}</span>
          </span>
          <span class="ticket-meta">${esc(ticket.email)}${ticket.phone ? ' · ' + esc(ticket.phone) : ''}</span>
          <span class="ticket-meta mono">Ticket #${ticket.ticket_id} · Age ${ticket.age}${ticket.promoted_from_waitlist ? ' · promoted' : ''}</span>
          <span class="ticket-foot">
            <span>${money(ticket.total_paid)} · <span data-ago="${esc(ticket.created_at)}">${esc(timeAgo(ticket.created_at))}</span></span>
            <span class="ticket-view-hint">View →</span>
          </span>
        </span>
      </button>`;
  }

  function renderTickets() {
    const list = $('#tickets-list');
    const summary = $('#tickets-summary');
    const countChip = $('#tickets-count-chip');
    if (!list || !state.tickets.data) return;
    const data = state.tickets.data;
    if (countChip && state.dashboard) countChip.textContent = `${state.dashboard.tickets.issued_total} issued`;
    const filtered = Boolean(state.tickets.q.trim() || state.tickets.status !== 'all');
    if (summary) {
      summary.innerHTML = `
        <span>${data.total === 0 ? 'No tickets found' : `Showing ${data.tickets.length} of ${data.total} ticket${data.total === 1 ? '' : 's'}`}</span>
        <span>${filtered ? 'Search + status filter active' : 'Newest bookings first'}</span>`;
    }
    if (!data.tickets.length) {
      list.innerHTML = filtered
        ? `<div class="card empty" style="grid-column:1/-1">
             <div class="empty-icon">${icon('search')}</div>
             <h3>No tickets match</h3>
             <p>Try a different search term or switch the status filter.</p>
             <button type="button" class="btn btn-ghost" data-clear-filters>Clear filters</button>
           </div>`
        : `<div class="card empty" style="grid-column:1/-1">
             <div class="empty-icon">${icon('ticket')}</div>
             <h3>No tickets yet</h3>
             <p>Your first booking is waiting. Pick a seat on the booking page and we'll handle the rest.</p>
             <button type="button" class="btn btn-primary" data-goto-book>${icon('ticket')} Book a seat</button>
           </div>`;
      return;
    }
    list.innerHTML = data.tickets.map(ticketCardHtml).join('');
  }

  // ------------------------------------------------------------------------
  // Waitlist view
  // ------------------------------------------------------------------------

  function renderWaitlistView() {
    $('#app').innerHTML = `
      <section class="view view-waitlist">
        <div class="view-head">
          <div>
            <div class="eyebrow">FIFO queue</div>
            <h1>Waiting list</h1>
            <p class="lede">First in, first out. When a seat frees up, the passenger at the front of the queue is promoted automatically into a new ticket.</p>
          </div>
          <span class="chip" id="waitlist-head-chip">${state.waitlist ? `${state.waitlist.count} / ${state.waitlist.capacity} in queue` : 'Loading…'}</span>
        </div>
        <div class="two-col waitlist-layout">
          <section class="card waitlist-form-card">
            <h2 class="card-title">Join the waiting list</h2>
            <p class="card-sub">We'll hold your place in line. If a seat opens, you're promoted automatically — no need to refresh.</p>
            <div class="waitlist-notice" id="waitlist-notice"></div>
            <form class="booking-form" id="waitlist-form" novalidate>
              <fieldset class="plain-fieldset" id="waitlist-fieldset">
                <legend class="sr-only">Waiting-list passenger details</legend>
                <div class="field-row">
                  <label class="field"><span>Full name</span>
                    <input type="text" name="name" maxlength="60" autocomplete="name" placeholder="Maya Chen">
                    <span class="field-error"></span>
                  </label>
                  <label class="field"><span>Age</span>
                    <input type="number" name="age" min="1" max="120" step="1" inputmode="numeric" placeholder="24">
                    <span class="field-error"></span>
                  </label>
                </div>
                <label class="field"><span>Email</span>
                  <input type="email" name="email" maxlength="120" autocomplete="email" placeholder="you@example.com">
                  <span class="field-error"></span>
                </label>
                <label class="field"><span>Phone <em>optional</em></span>
                  <input type="tel" name="phone" maxlength="20" autocomplete="tel" placeholder="+1 555 010 2030">
                  <span class="field-error"></span>
                </label>
                <button type="submit" class="btn btn-primary btn-lg" id="btn-join-waitlist">${icon('queue')} Join the waiting list</button>
              </fieldset>
            </form>
            <div class="queue-ring-wrap" id="queue-ring-wrap"></div>
          </section>
          <section class="card queue-card">
            <div class="card-head">
              <h2 class="card-title">Queue order</h2>
              <span class="chip" id="waitlist-count-chip">0 / 15</span>
            </div>
            <div id="waitlist-list">
              <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
            </div>
            <div id="waitlist-promoted"></div>
          </section>
        </div>
      </section>`;

    $('#waitlist-form').addEventListener('submit', handleWaitlistSubmit);
    $('#waitlist-notice').addEventListener('click', (event) => {
      if (event.target.closest('[data-action="goto-book"]')) navigate('book');
    });
    $('#waitlist-list').addEventListener('click', (event) => {
      const leave = event.target.closest('[data-leave-id]');
      if (leave) {
        handleLeaveWaitlist(Number(leave.dataset.leaveId), leave.dataset.name, Number(leave.dataset.position));
        return;
      }
      if (event.target.closest('[data-action="goto-book"]')) navigate('book');
    });
    $('#waitlist-promoted').addEventListener('click', (event) => {
      const item = event.target.closest('[data-ticket-id]');
      if (item) openTicketDetail(Number(item.dataset.ticketId));
    });
    if (state.waitlist) renderWaitlist();
  }

  function renderWaitlist() {
    if (!state.waitlist) return;
    const waitlist = state.waitlist;
    const full = waitlist.count >= waitlist.capacity;
    const available = state.seats ? state.seats.summary.available : null;

    const headChip = $('#waitlist-head-chip');
    if (headChip) headChip.textContent = `${waitlist.count} / ${waitlist.capacity} in queue`;
    const countChip = $('#waitlist-count-chip');
    if (countChip) countChip.textContent = `${waitlist.count} / ${waitlist.capacity}`;

    const fieldset = $('#waitlist-fieldset');
    if (fieldset) fieldset.disabled = full;
    const joinButton = $('#btn-join-waitlist');
    if (joinButton) joinButton.disabled = full;

    const notice = $('#waitlist-notice');
    if (notice) {
      if (full) {
        notice.innerHTML = `<div class="banner banner-warn">${icon('alert')}<div><strong>Waiting list is full (${waitlist.capacity} / ${waitlist.capacity}).</strong><span>A spot must open before new names can join. Check back soon.</span></div></div>`;
      } else if (available === 0) {
        notice.innerHTML = `<div class="banner banner-info">${icon('info')}<div><strong>All seats are currently booked.</strong><span>Join the line — the first person is promoted automatically when a seat opens.</span></div></div>`;
      } else if (available !== null) {
        notice.innerHTML = `<div class="banner banner-info">${icon('info')}<div><strong>Seats are open right now.</strong><span>You can book instantly for as low as ${price(Math.min(...state.event.tiers.map((tier) => tier.price)))} — or hold a place in line here.</span></div><button type="button" class="btn btn-ghost btn-sm" data-action="goto-book">Book now</button></div>`;
      } else {
        notice.innerHTML = '';
      }
    }

    const ring = $('#queue-ring-wrap');
    if (ring) {
      ring.innerHTML = `${renderQueueRing(waitlist.count, waitlist.capacity)}
        <p class="ring-caption">FIFO circular queue · ${waitlist.capacity} slots · front is promoted first</p>`;
    }

    const list = $('#waitlist-list');
    if (list) {
      if (!waitlist.entries.length) {
        list.innerHTML = `<div class="empty">
          <div class="empty-icon">${icon('queue')}</div>
          <h3>The queue is empty</h3>
          <p>No one is waiting right now. This is the moment to grab a seat before the queue fills up again.</p>
          <button type="button" class="btn btn-primary" data-action="goto-book">${icon('ticket')} Book a seat</button>
        </div>`;
      } else {
        list.innerHTML = `<div class="queue-list">${waitlist.entries.map((entry, index) => `
          <div class="queue-item ${index === 0 ? 'is-next' : ''} ${entry.id === state.waitlistJustAdded ? 'just-added' : ''}">
            <div class="queue-pos">${entry.position}</div>
            <div class="queue-main">
              <div class="queue-name-line">
                <strong>${esc(entry.name)}</strong>
                ${index === 0 ? '<span class="chip next-chip">Next up</span>' : ''}
              </div>
              <div class="queue-meta">${esc(entry.email)}${entry.phone ? ' · ' + esc(entry.phone) : ''} · Age ${entry.age}</div>
              <div class="queue-joined">Joined ${esc(fmtDate(entry.joined_at))} · <span data-ago="${esc(entry.joined_at)}">${esc(timeAgo(entry.joined_at))}</span></div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm leave-btn" data-leave-id="${entry.id}" data-name="${esc(entry.name)}" data-position="${entry.position}" aria-label="Remove ${esc(entry.name)} from the waiting list">${icon('leave')} <span>Leave</span></button>
          </div>`).join('')}</div>`;
      }
      state.waitlistJustAdded = null;
    }

    const promoted = $('#waitlist-promoted');
    if (promoted) {
      if (waitlist.recent_promoted && waitlist.recent_promoted.length) {
        promoted.innerHTML = `
          <div class="promoted-block">
            <h4 class="section-title">Recently promoted</h4>
            <div class="promoted-list">
              ${waitlist.recent_promoted.map((item) => `
                <button type="button" class="promoted-item" data-ticket-id="${item.ticket_id}" aria-label="View promoted ticket #${item.ticket_id}">
                  ${icon('sparkles')}
                  <span class="promoted-name">${esc(item.name)}</span>
                  <span class="promoted-seat">Seat ${esc(item.seat_label)} · #${item.ticket_id}</span>
                  <span class="promoted-time" data-ago="${esc(item.promoted_at)}">${esc(timeAgo(item.promoted_at))}</span>
                </button>`).join('')}
            </div>
          </div>`;
      } else {
        promoted.innerHTML = '';
      }
    }
  }

  function renderQueueRing(count, capacity) {
    const size = 230;
    const center = size / 2;
    const radius = 86;
    const dots = [];
    for (let i = 0; i < capacity; i += 1) {
      const angle = (-90 + (i * 360) / capacity) * (Math.PI / 180);
      const x = center + radius * Math.cos(angle);
      const y = center + radius * Math.sin(angle);
      const filled = i < count;
      const isFront = i === 0 && count > 0;
      let fill = '#f9fafb';
      let stroke = '#d1d5db';
      if (filled) {
        const t = count > 1 ? i / (count - 1) : 0;
        fill = isFront ? '#2563eb' : mixHex('#dbeafe', '#e0e7ff', t);
        stroke = isFront ? '#1d4ed8' : '#bfdbfe';
      }
      dots.push(`<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${filled ? 11 : 8.5}" fill="${fill}" stroke="${stroke}" stroke-width="${isFront ? 2.5 : 1.2}" class="ring-dot${isFront ? ' ring-front' : ''}" />`);
      if (filled) {
        dots.push(`<text x="${x.toFixed(1)}" y="${(y + 3.3).toFixed(1)}" text-anchor="middle" class="ring-num${isFront ? ' ring-num-front' : ''}">${i + 1}</text>`);
      }
    }
    return `
      <svg class="queue-ring" viewBox="0 0 ${size} ${size}" role="img" aria-label="Waiting list ring: ${count} of ${capacity} slots filled">
        <circle cx="${center}" cy="${center}" r="${radius}" class="ring-track" />
        ${count > 0 ? `<path d="M${center} 13l6 9h-12z" fill="#2563eb" aria-hidden="true"/>` : ''}
        ${dots.join('')}
        <text x="${center}" y="${center - 2}" text-anchor="middle" class="ring-center-value">${count}<tspan font-size="13" fill="#6b7280"> / ${capacity}</tspan></text>
        <text x="${center}" y="${center + 18}" text-anchor="middle" class="ring-center-label">in queue</text>
      </svg>`;
  }

  async function handleWaitlistSubmit(event) {
    event.preventDefault();
    const form = event.target;
    clearFormErrors(form);
    const name = String(form.elements.name.value || '').trim();
    const ageRaw = String(form.elements.age.value || '').trim();
    const age = Number(ageRaw);
    const email = String(form.elements.email.value || '').trim();
    const phone = String(form.elements.phone.value || '').trim();
    const errors = {};
    if (name.length < 2) errors.name = 'Please enter your full name (at least 2 characters).';
    else if (name.length > 60) errors.name = 'Name must be at most 60 characters.';
    if (!ageRaw || !Number.isInteger(age) || age < 1 || age > 120) {
      errors.age = 'Age must be a whole number from 1 to 120.';
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      errors.email = 'Enter a valid email address.';
    }
    if (phone && (!/^[0-9+()\-.\s]{7,20}$/.test(phone) || (phone.match(/\d/g) || []).length < 7)) {
      errors.phone = 'Enter a valid phone number or leave it blank.';
    }
    if (Object.keys(errors).length) {
      showFormErrors(form, errors);
      return;
    }

    const submit = $('#btn-join-waitlist');
    if (submit) {
      submit.disabled = true;
      submit.innerHTML = `<span class="spinner" aria-hidden="true"></span> Joining the line…`;
    }
    try {
      const result = await api('/api/waitlist', {
        method: 'POST',
        body: { name, age, email, phone },
      });
      toast(result.message, 'success');
      state.waitlistJustAdded = result.entry.id;
      form.reset();
      clearFormErrors(form);
      await refreshAll();
    } catch (err) {
      if (err.details && err.details.field && ['name', 'age', 'email', 'phone'].includes(err.details.field)) {
        showFormErrors(form, { [err.details.field]: err.message });
      } else {
        toast(err.message, 'error');
      }
      if (['WAITLIST_FULL', 'ALREADY_WAITLISTED', 'NOT_WAITING'].includes(err.code)) {
        await refreshAll().catch(() => {});
      }
    } finally {
      if (submit && submit.isConnected) {
        const fieldset = $('#waitlist-fieldset');
        submit.disabled = fieldset ? fieldset.disabled : false;
        submit.innerHTML = `${icon('queue')} Join the waiting list`;
      }
    }
  }

  async function handleLeaveWaitlist(id, name, position) {
    const confirmed = await confirmDialog({
      title: 'Leave the waiting list?',
      bodyHtml: `<p><strong>${esc(name)}</strong> will give up position <strong>#${position}</strong> in the queue.</p>
        <p>If a seat opens after this, the next person in line will be promoted instead.</p>`,
      confirmLabel: 'Leave waitlist',
      cancelLabel: 'Stay in line',
      danger: true,
    });
    if (!confirmed) return;
    try {
      const result = await api(`/api/waitlist/${id}`, { method: 'DELETE' });
      toast(result.message, 'success');
      await refreshAll();
    } catch (err) {
      toast(err.message, 'error');
      await refreshAll().catch(() => {});
    }
  }

  // ------------------------------------------------------------------------
  // Restore view
  // ------------------------------------------------------------------------

  function renderRestoreView() {
    $('#app').innerHTML = `
      <section class="view view-restore">
        <div class="view-head">
          <div>
            <div class="eyebrow">LIFO stack</div>
            <h1>Cancelled tickets</h1>
            <p class="lede">Restore a cancelled booking to put it back in play. The most recent cancellation sits on top — restore it first, or pick any ticket below.</p>
          </div>
          <span class="chip" id="stack-head-chip">${state.stack ? `${state.stack.depth} / ${state.stack.capacity} on stack` : 'Loading…'}</span>
        </div>
        <div class="two-col restore-layout">
          <section class="card stack-list-card">
            <div class="card-head">
              <h2 class="card-title">Restore stack</h2>
              <span class="chip" id="stack-count-chip">0 / 20</span>
            </div>
            <div class="banner banner-info stack-banner">
              ${icon('info')}
              <div>
                <strong>How restoring works</strong>
                <span>Restoring reverses the refund and reinstates the ticket. It reuses the original seat when free, otherwise the next free seat in the same tier (or any free seat). If all 20 seats are taken, a ticket can't be restored.</span>
              </div>
            </div>
            <div class="stack-list" id="stack-list">
              <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
            </div>
          </section>
          <aside class="card stack-meter-card">
            <h2 class="card-title">Stack depth</h2>
            <p class="card-sub">Newest cancellation on top. LIFO — last in, first out.</p>
            <div class="stack-meter-wrap" id="stack-meter-wrap"></div>
            <div class="stack-side-stats" id="stack-side-stats"></div>
          </aside>
        </div>
      </section>`;

    $('#stack-list').addEventListener('click', async (event) => {
      const restore = event.target.closest('[data-restore-id]');
      if (restore) {
        restore.disabled = true;
        await handleRestoreFromStack(Number(restore.dataset.restoreId));
        return;
      }
      if (event.target.closest('[data-action="goto-tickets"]')) navigate('tickets');
    });
    if (state.stack) renderStack();
  }

  function renderStack() {
    if (!state.stack) return;
    const stack = state.stack;
    const countChip = $('#stack-count-chip');
    if (countChip) countChip.textContent = `${stack.depth} / ${stack.capacity}`;
    const headChip = $('#stack-head-chip');
    if (headChip) headChip.textContent = `${stack.depth} / ${stack.capacity} on stack`;

    const list = $('#stack-list');
    if (list) {
      if (!stack.entries.length) {
        list.innerHTML = `<div class="empty">
          <div class="empty-icon">${icon('layers')}</div>
          <h3>The stack is empty</h3>
          <p>No cancelled tickets are waiting to be restored. If a booking is cancelled, it will land here — newest on top.</p>
          <button type="button" class="btn btn-ghost" data-action="goto-tickets">${icon('ticket')} View all tickets</button>
        </div>`;
      } else {
        list.innerHTML = stack.entries.map((entry) => `
          <article class="stack-item ${entry.is_top ? 'is-top' : ''}">
            <div class="stack-tile">
              <span class="seat-big">${esc(entry.seat_label)}</span>
              <small>${esc(entry.tier)}</small>
            </div>
            <div class="stack-main">
              <div class="stack-title-line">
                <strong>${esc(entry.name)}</strong>
                ${entry.is_top ? '<span class="chip top-chip">Top of stack</span>' : ''}
              </div>
              <div class="stack-meta">Ticket #${entry.ticket_id} · ${esc(entry.email)}</div>
              <div class="stack-meta2">Cancelled ${esc(fmtDate(entry.cancelled_at))} · <span data-ago="${esc(entry.cancelled_at)}">${esc(timeAgo(entry.cancelled_at))}</span></div>
            </div>
            <div class="stack-right">
              <div class="stack-refund"><label>Refund</label><strong>${money(entry.refund_amount)}</strong></div>
              <button type="button" class="btn btn-primary btn-sm" data-restore-id="${entry.ticket_id}">${icon('restore')} Restore</button>
            </div>
          </article>`).join('');
      }
    }

    const meter = $('#stack-meter-wrap');
    if (meter) {
      const slots = [];
      for (let slot = stack.capacity - 1; slot >= 0; slot -= 1) {
        const filled = slot < stack.depth;
        const isTop = filled && slot === stack.depth - 1;
        slots.push(`<div class="stack-slot ${filled ? 'filled' : ''} ${isTop ? 'top' : ''}">${isTop ? '<span class="slot-tag">Next to restore</span>' : ''}</div>`);
      }
      meter.innerHTML = `<div class="stack-meter">${slots.join('')}</div>`;
    }

    const sideStats = $('#stack-side-stats');
    if (sideStats) {
      const totalRefund = stack.entries.reduce((sum, entry) => sum + Number(entry.refund_amount || 0), 0);
      sideStats.innerHTML = `
        <div class="mini-stat"><label>Refunded on stack</label><strong>${money(totalRefund)}</strong></div>
        <div class="mini-stat"><label>Top ticket</label><strong>${stack.entries.length ? '#' + stack.entries[0].ticket_id : '—'}</strong></div>
        <div class="mini-stat"><label>Slots left</label><strong>${stack.capacity - stack.depth} / ${stack.capacity}</strong></div>`;
    }
  }

  async function handleRestoreFromStack(ticketId) {
    try {
      const result = await api(`/api/tickets/${ticketId}/restore`, { method: 'POST' });
      toast(result.message, 'success');
      await refreshAll();
    } catch (err) {
      toast(err.message, 'error');
      await refreshAll().catch(() => {});
    }
  }

  // ------------------------------------------------------------------------
  // Activity view
  // ------------------------------------------------------------------------

  function renderActivityView() {
    $('#app').innerHTML = `
      <section class="view view-activity">
        <div class="view-head">
          <div>
            <div class="eyebrow">Audit trail</div>
            <h1>Activity log</h1>
            <p class="lede">Every booking, waitlist move, cancellation, promotion and check-in — newest first. The latest 500 operations are kept.</p>
          </div>
          <div class="head-actions">
            <a class="btn btn-ghost btn-sm" href="/api/export/history.csv" download>${icon('download')} Export log CSV</a>
            <a class="btn btn-ghost btn-sm" href="/api/export/tickets.csv" download>${icon('download')} Export tickets CSV</a>
          </div>
        </div>
        <div class="card activity-card">
          <div class="toolbar">
            <div class="search-box">
              ${icon('search')}
              <input type="search" id="history-search" placeholder="Search by name, ticket ID, seat, action or detail…" autocomplete="off" maxlength="100" aria-label="Search activity" value="${esc(state.history.q)}">
            </div>
            <div class="filter-chips" id="history-filters">
              ${HISTORY_FILTERS.map(([value, label]) => `<button type="button" class="filter-chip ${state.history.action === value ? 'active' : ''}" data-action-key="${value}">${label}</button>`).join('')}
            </div>
          </div>
          <div class="list-summary" id="history-summary"></div>
          <div id="history-list">
            <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
          </div>
        </div>
      </section>`;

    const search = $('#history-search');
    search.addEventListener('input', debounce(() => {
      state.history.q = search.value;
      loadHistory();
    }, 220));
    $('#history-filters').addEventListener('click', (event) => {
      const button = event.target.closest('[data-action-key]');
      if (!button) return;
      state.history.action = button.dataset.actionKey;
      $$('#history-filters .filter-chip').forEach((chip) => chip.classList.toggle('active', chip === button));
      loadHistory();
    });
    $('#history-list').addEventListener('click', (event) => {
      const ticketBtn = event.target.closest('[data-ticket-id]');
      if (ticketBtn) {
        openTicketDetail(Number(ticketBtn.dataset.ticketId));
        return;
      }
      if (event.target.closest('[data-clear-history]')) {
        state.history.q = '';
        state.history.action = 'all';
        renderActivityView();
        loadHistory();
        return;
      }
      if (event.target.closest('[data-goto-book]')) navigate('book');
    });
    if (state.history.data) renderHistory();
  }

  async function loadHistory() {
    const seq = ++state.history.seq;
    const params = new URLSearchParams();
    if (state.history.action !== 'all') params.set('action', state.history.action);
    if (state.history.q.trim()) params.set('q', state.history.q.trim());
    params.set('limit', '500');
    try {
      const data = await api(`/api/history?${params.toString()}`);
      if (seq !== state.history.seq) return;
      state.history.data = data;
      if (state.route === 'activity') renderHistory();
    } catch (err) {
      if (seq !== state.history.seq) return;
      toast(err.message, 'error');
    }
  }

  function renderHistory() {
    if (!state.history.data) return;
    const data = state.history.data;
    const summary = $('#history-summary');
    if (summary) {
      summary.innerHTML = `
        <span>${data.total === 0 ? 'No operations match' : `Showing ${data.entries.length} of ${data.total} matching operations`}</span>
        <span>${data.total_all} records kept (max ${data.capacity})</span>`;
    }
    const list = $('#history-list');
    if (!list) return;
    if (!data.entries.length) {
      const filtered = Boolean(state.history.q.trim() || state.history.action !== 'all');
      list.innerHTML = `<div class="empty">
        <div class="empty-icon">${icon('activity')}</div>
        <h3>${filtered ? 'No matching activity' : 'No activity yet'}</h3>
        <p>${filtered ? 'Try another search term or action filter.' : 'Bookings, waitlist moves, cancellations and check-ins will appear here as they happen.'}</p>
        ${filtered ? '<button type="button" class="btn btn-ghost" data-clear-history>Clear filters</button>' : '<button type="button" class="btn btn-primary" data-goto-book>Book your first ticket</button>'}
      </div>`;
      return;
    }
    list.innerHTML = `<div class="log-list">${data.entries.map((entry) => {
      const meta = ACTION_META[entry.action] || { label: entry.action, cls: '', icon: 'activity' };
      return `<div class="log-row ${meta.cls}">
        <div class="log-icon">${icon(meta.icon)}</div>
        <div class="log-main">
          <div class="log-title"><span class="log-action">${esc(meta.label)}</span><span aria-hidden="true">·</span><strong>${esc(entry.name)}</strong></div>
          <div class="log-detail">${esc(entry.detail || '—')}</div>
          <div class="log-meta">
            ${entry.ticket_id > 0
              ? `<button type="button" class="link-btn" data-ticket-id="${entry.ticket_id}">Ticket #${entry.ticket_id}</button>`
              : '<span>Waiting-list entry</span>'}
            ${entry.seat_label ? `<span>Seat ${esc(entry.seat_label)}</span>` : ''}
            <span>${esc(fmtDate(entry.created_at))}</span>
          </div>
        </div>
        <time class="log-time" data-ago="${esc(entry.created_at)}" title="${esc(fmtFullDate(entry.created_at))}">${esc(timeAgo(entry.created_at))}</time>
      </div>`;
    }).join('')}</div>`;
  }

  // ------------------------------------------------------------------------
  // Dashboard view
  // ------------------------------------------------------------------------

  function renderDashboardView() {
    $('#app').innerHTML = `
      <section class="view view-dashboard">
        <div class="view-head">
          <div>
            <div class="eyebrow">Box office</div>
            <h1>Dashboard</h1>
            <p class="lede">A live pulse of the house — sales, revenue, queue, restore stack and door check-in.</p>
          </div>
          <span class="chip" id="dash-updated">${icon('activity')} Live data</span>
        </div>
        <div class="kpi-grid" id="kpi-grid"></div>
        <div class="dash-grid">
          <section class="card">
            <div class="card-head"><h2 class="card-title">Occupancy</h2><span class="chip" id="occupancy-chip">—</span></div>
            <div class="occupancy-body" id="occupancy-body">
              <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
            </div>
          </section>
          <section class="card">
            <div class="card-head"><h2 class="card-title">Revenue by tier</h2><span class="chip" id="revenue-chip">—</span></div>
            <div class="revenue-body" id="revenue-body">
              <div class="loading-block"><span class="spinner-lg" aria-hidden="true"></span></div>
            </div>
          </section>
          <section class="card">
            <div class="card-head"><h2 class="card-title">Seat array</h2><span class="chip">seatOccupied[1..20]</span></div>
            <p class="card-sub">A live view of the 20-seat array from the original C design — now backed by SQLite. Click an occupied seat to open its ticket.</p>
            <div class="array-wrap" id="seat-array"></div>
          </section>
          <section class="card">
            <div class="card-head"><h2 class="card-title">Door check-in</h2><span class="chip">${icon('door')} Staff</span></div>
            <p class="card-sub">Type a ticket ID or seat label (e.g. <span class="mono">1001</span> or <span class="mono">A3</span>) to admit a guest at the door.</p>
            <form class="checkin-form" id="checkin-form" novalidate>
              <input type="text" id="checkin-input" placeholder="Ticket ID or seat (1001 / A3)" autocomplete="off" maxlength="20" aria-label="Ticket ID or seat for check-in">
              <button type="submit" class="btn btn-primary" id="btn-checkin">${icon('checkin')} Check in</button>
            </form>
            <div class="checkin-result hint" id="checkin-result" aria-live="polite">
              <div class="result-icon">${icon('door')}</div>
              <div class="result-main">
                <div class="result-title">Ready for doors</div>
                <div class="result-detail">Type a ticket ID or seat to verify entry.</div>
              </div>
            </div>
            <div class="recent-checkins" id="recent-checkins"></div>
          </section>
        </div>
        <section class="card tools-card">
          <div class="tools-row">
            <div>
              <h2 class="card-title">Box office tools</h2>
              <p class="card-sub">Download a snapshot for reporting, or reset the house for a fresh demo. Reset cannot be undone.</p>
            </div>
            <div class="tools-actions">
              <a class="btn btn-ghost btn-sm" href="/api/export/tickets.csv" download>${icon('download')} Tickets CSV</a>
              <a class="btn btn-ghost btn-sm" href="/api/export/history.csv" download>${icon('download')} History CSV</a>
              <button type="button" class="btn btn-danger btn-sm" id="btn-reset">${icon('refresh')} Reset box office</button>
            </div>
          </div>
        </section>
      </section>`;

    $('#checkin-form').addEventListener('submit', handleCheckinSubmit);
    $('#btn-reset').addEventListener('click', handleResetBoxOffice);
    $('#recent-checkins').addEventListener('click', (event) => {
      const item = event.target.closest('[data-ticket-id]');
      if (item) openTicketDetail(Number(item.dataset.ticketId));
    });
    $('#seat-array').addEventListener('click', (event) => {
      const cell = event.target.closest('[data-seat]');
      if (!cell) return;
      if (cell.dataset.ticketId) {
        openTicketDetail(Number(cell.dataset.ticketId));
      } else if (cell.dataset.status === 'available') {
        state.pendingSeatNo = Number(cell.dataset.seat);
        navigate('book');
      }
    });
    if (state.dashboard && state.seats) updateDashboard();
  }

  function updateDashboard() {
    if (!state.dashboard || !state.seats) return;
    const dashboard = state.dashboard;
    const seats = state.seats;
    const updated = $('#dash-updated');
    if (updated) {
      updated.innerHTML = `${icon('activity')} Synced ${new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' })}`;
    }

    const kpiGrid = $('#kpi-grid');
    if (kpiGrid) {
      const wait = dashboard.waitlist;
      const kpis = [
        {
          cls: 'revenue',
          label: 'Active revenue',
          icon: 'card',
          value: money(dashboard.revenue.active_revenue),
          sub: `${dashboard.seats.occupied} active ticket${dashboard.seats.occupied === 1 ? '' : 's'} · avg ${money(dashboard.revenue.average_active_ticket)}`,
        },
        {
          cls: 'occupancy',
          label: 'Occupancy',
          icon: 'chart',
          value: `${dashboard.seats.occupancy_percent}%`,
          sub: `${dashboard.seats.occupied} of ${dashboard.seats.total} seats filled`,
        },
        {
          cls: 'issued',
          label: 'Tickets issued',
          icon: 'ticket',
          value: String(dashboard.tickets.issued_total),
          sub: `Next ticket #${dashboard.tickets.next_ticket_id}`,
        },
        {
          cls: 'checkedin',
          label: 'Checked in',
          icon: 'checkin',
          value: String(seats.summary.checked_in),
          sub: `of ${dashboard.seats.occupied} active at the door`,
        },
        {
          cls: 'waitlist',
          label: 'Waiting list',
          icon: 'queue',
          value: `${wait.waiting} / ${wait.capacity}`,
          sub: `${wait.promoted_total} promoted all-time`,
        },
        {
          cls: 'refunds',
          label: 'Refunds pending',
          icon: 'restore',
          value: money(dashboard.revenue.refunded_amount),
          sub: `${dashboard.stack.depth} ticket${dashboard.stack.depth === 1 ? '' : 's'} on restore stack`,
        },
      ];
      kpiGrid.innerHTML = kpis.map((kpi) => `
        <div class="kpi ${kpi.cls}">
          <div class="kpi-head"><span class="kpi-label">${esc(kpi.label)}</span><span class="kpi-icon">${icon(kpi.icon)}</span></div>
          <div class="kpi-value">${esc(kpi.value)}</div>
          <div class="kpi-sub">${esc(kpi.sub)}</div>
        </div>`).join('');
    }

    const occupancyChip = $('#occupancy-chip');
    if (occupancyChip) occupancyChip.textContent = `${dashboard.seats.occupied} / ${dashboard.seats.total}`;
    const occupancyBody = $('#occupancy-body');
    if (occupancyBody) {
      const total = dashboard.seats.total;
      const circumference = 2 * Math.PI * 54;
      const confirmedLen = (dashboard.seats.confirmed / total) * circumference;
      const checkedLen = (dashboard.seats.checked_in / total) * circumference;
      const confirmedSegment = dashboard.seats.confirmed > 0
        ? `<circle cx="80" cy="80" r="54" class="donut-seg" stroke="url(#grad-confirmed)" stroke-dasharray="${confirmedLen} ${circumference - confirmedLen}" stroke-dashoffset="0"/>`
        : '';
      const checkedSegment = dashboard.seats.checked_in > 0
        ? `<circle cx="80" cy="80" r="54" class="donut-seg" stroke="url(#grad-checked)" stroke-dasharray="${checkedLen} ${circumference - checkedLen}" stroke-dashoffset="${-confirmedLen}"/>`
        : '';
      occupancyBody.innerHTML = `
        <svg class="donut" viewBox="0 0 160 160" role="img" aria-label="Occupancy ${dashboard.seats.occupancy_percent} percent">
          <defs>
            <linearGradient id="grad-confirmed" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2563eb"/><stop offset="1" stop-color="#60a5fa"/></linearGradient>
            <linearGradient id="grad-checked" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#059669"/><stop offset="1" stop-color="#34d399"/></linearGradient>
          </defs>
          <circle cx="80" cy="80" r="54" class="donut-track"/>
          ${confirmedSegment}
          ${checkedSegment}
          <text x="80" y="78" text-anchor="middle" class="donut-value">${Math.round(dashboard.seats.occupancy_percent)}%</text>
          <text x="80" y="96" text-anchor="middle" class="donut-label">occupied</text>
        </svg>
        <div class="donut-legend">
          <div class="donut-legend-row"><i class="legend-swatch sw-confirmed"></i>Confirmed<strong>${dashboard.seats.confirmed}</strong></div>
          <div class="donut-legend-row"><i class="legend-swatch sw-checkedin"></i>Checked in<strong>${dashboard.seats.checked_in}</strong></div>
          <div class="donut-legend-row"><i class="legend-swatch sw-open"></i>Available<strong>${dashboard.seats.available}</strong></div>
        </div>`;
    }

    const revenueChip = $('#revenue-chip');
    if (revenueChip) revenueChip.textContent = money(dashboard.revenue.active_revenue);
    const revenueBody = $('#revenue-body');
    if (revenueBody) {
      const tiers = Object.entries(dashboard.revenue.by_tier);
      const maxRevenue = Math.max(1, ...tiers.map(([, tier]) => Number(tier.revenue) || 0));
      revenueBody.innerHTML = tiers.map(([name, tier]) => {
        const cls = TIER_CLASS[name] || '';
        const width = Math.max(0, Math.round((Number(tier.revenue) / maxRevenue) * 100));
        return `<div class="tier-row ${cls}">
          <div class="tier-row-head">
            <span class="tier-name"><i class="tier-dot"></i>${esc(name)} <em>${tier.tickets} ticket${tier.tickets === 1 ? '' : 's'}</em></span>
            <strong>${money(tier.revenue)}</strong>
          </div>
          <div class="tier-bar-track"><div class="tier-bar" style="width:${tier.revenue > 0 ? width : 0}%"></div></div>
        </div>`;
      }).join('') + `
        <div class="tier-foot">
          <span>Active revenue <strong>${money(dashboard.revenue.active_revenue)}</strong></span>
          <span>Refunded on cancellations <strong>${money(dashboard.revenue.refunded_amount)}</strong></span>
        </div>`;
    }

    const array = $('#seat-array');
    if (array) {
      const rows = state.event.rows.map((row) => {
        const rowSeats = seats.seats.filter((seat) => seat.row === row.row);
        return `<div class="array-row">
          <span class="array-row-label">${esc(row.row)}</span>
          <div class="array-cells">
            ${rowSeats.map((seat) => {
              const stateClass = seat.status === 'available' ? 'available' : (seat.checked_in ? 'checked_in' : 'confirmed');
              const title = seat.status === 'available'
                ? `Seat ${seat.seat_label} · available · ${money(seat.price)}`
                : `Seat ${seat.seat_label} · ${seat.checked_in ? 'checked in' : 'confirmed'} · Ticket #${seat.ticket_id}`;
              return `<button type="button" class="array-cell ${stateClass}" data-seat="${seat.seat_no}"
                ${seat.ticket_id ? `data-ticket-id="${seat.ticket_id}"` : ''} data-status="${seat.status}"
                title="${esc(title)}" aria-label="${esc(title)}">${esc(seat.seat_label)}</button>`;
            }).join('')}
          </div>
        </div>`;
      }).join('');
      array.innerHTML = `${rows}
        <div class="array-legend">
          <span class="legend-item"><i class="legend-swatch sw-confirmed"></i>Confirmed</span>
          <span class="legend-item"><i class="legend-swatch sw-checkedin"></i>Checked in</span>
          <span class="legend-item"><i class="legend-swatch sw-available"></i>Available</span>
        </div>`;
    }

    const recent = $('#recent-checkins');
    if (recent) {
      const checkins = dashboard.recent_checkins || [];
      if (checkins.length) {
        recent.innerHTML = `
          <h4 class="section-title" style="margin-top:16px">Recently checked in</h4>
          <div class="recent-list">
            ${checkins.map((entry) => `
              <button type="button" class="recent-checkin" data-ticket-id="${entry.ticket_id}" aria-label="Open ticket #${entry.ticket_id} for ${esc(entry.name)}">
                <span class="rc-icon">${icon('check')}</span>
                <span class="rc-name">${esc(entry.name)}</span>
                <span class="rc-seat">Seat ${esc(entry.seat_label)} · #${entry.ticket_id}</span>
                <span class="rc-time" data-ago="${esc(entry.checked_in_at)}">${esc(timeAgo(entry.checked_in_at))}</span>
              </button>`).join('')}
          </div>`;
      } else {
        recent.innerHTML = '';
      }
    }
  }

  function setCheckinResult(type, data, extra = '') {
    const node = $('#checkin-result');
    if (!node) return;
    node.className = `checkin-result ${type}`;
    node.classList.remove('shake');
    if (type === 'error') {
      void node.offsetWidth;
      node.classList.add('shake');
    }
    let iconName = type === 'success' ? 'check' : type === 'warn' ? 'clock' : 'alert';
    let title = 'Check-in update';
    let detail = extra;
    let meta = '';
    if (data && data.ticket) {
      const ticket = data.ticket;
      title = type === 'success' ? 'Welcome in!' : 'Checked in';
      detail = `<strong>${esc(ticket.name)}</strong> · Seat ${esc(ticket.seat_label)} · ${esc(ticket.tier)}`;
      meta = `<span>Ticket #${ticket.ticket_id}</span><span>${esc(ticket.email)}</span>`;
    } else if (data && data.title) {
      title = data.title;
      detail = data.detail || '';
      meta = data.meta || '';
    }
    node.innerHTML = `
      <div class="result-icon">${icon(iconName)}</div>
      <div class="result-main">
        <div class="result-title">${esc(title)}</div>
        <div class="result-detail">${detail}</div>
        ${meta ? `<div class="result-meta">${meta}</div>` : ''}
      </div>`;
  }

  async function handleCheckinSubmit(event) {
    event.preventDefault();
    const input = $('#checkin-input');
    const button = $('#btn-checkin');
    if (!input) return;
    const raw = input.value.trim();
    if (!raw) {
      setCheckinResult('error', { title: 'Enter a ticket ID or seat', detail: 'Try a ticket number like 1001 or a seat label like A3.' });
      input.focus();
      return;
    }
    let ticketId = null;
    const seatMatch = raw.match(/^([a-dA-D])\s*-?\s*([1-5])$/);
    if (seatMatch) {
      const label = `${seatMatch[1].toUpperCase()}${seatMatch[2]}`;
      if (!state.seats) {
        setCheckinResult('error', { title: 'Seat map unavailable', detail: 'Refresh the dashboard and try again.' });
        return;
      }
      const seat = state.seats.seats.find((s) => s.seat_label.toUpperCase() === label);
      if (!seat || seat.status === 'available') {
        setCheckinResult('error', {
          title: 'No ticket at that seat',
          detail: seat ? `Seat ${label} is currently available — nobody is checked in there.` : `Seat ${label} doesn't exist in this venue.`,
        });
        input.select();
        return;
      }
      ticketId = seat.ticket_id;
    } else if (/^#?\d+$/.test(raw)) {
      ticketId = Number(raw.replace('#', ''));
    } else {
      setCheckinResult('error', {
        title: 'Unrecognised input',
        detail: 'Enter a numeric ticket ID (e.g. 1001) or a seat label (e.g. A3).',
      });
      input.select();
      return;
    }

    if (button) {
      button.disabled = true;
      button.innerHTML = `<span class="spinner" aria-hidden="true"></span> Checking…`;
    }
    try {
      const result = await api(`/api/tickets/${ticketId}/checkin`, { method: 'POST' });
      setCheckinResult('success', { ticket: result.ticket });
      toast(result.message, 'success');
      input.value = '';
      await refreshAll();
    } catch (err) {
      if (err.code === 'ALREADY_CHECKED_IN') {
        setCheckinResult('warn', {
          title: 'Already checked in',
          detail: err.message,
          meta: err.details && err.details.checked_in_at
            ? `<span>First admitted ${esc(fmtDate(err.details.checked_in_at))}</span>`
            : '',
        });
      } else if (err.code === 'TICKET_CANCELLED') {
        setCheckinResult('error', { title: 'Cancelled ticket', detail: err.message });
      } else if (err.code === 'TICKET_NOT_FOUND' || err.code === 'NOT_FOUND') {
        setCheckinResult('error', { title: 'Ticket not found', detail: err.message });
      } else {
        setCheckinResult('error', { title: 'Check-in failed', detail: err.message });
      }
      input.select();
      await refreshAll().catch(() => {});
    } finally {
      if (button && button.isConnected) {
        button.disabled = false;
        button.innerHTML = `${icon('checkin')} Check in`;
      }
    }
  }

  async function handleResetBoxOffice() {
    const confirmed = await confirmDialog({
      title: 'Reset the box office?',
      bodyHtml: `<p>This clears <strong>all tickets, waitlist entries, the restore stack and the activity log</strong>, and resets ticket IDs to #1001.</p>
        <p>This cannot be undone.</p>`,
      confirmLabel: 'Reset everything',
      cancelLabel: 'Keep data',
      danger: true,
      requireText: 'RESET',
    });
    if (!confirmed) return;
    try {
      const result = await api('/api/admin/reset', { method: 'POST', body: { confirm: 'RESET' } });
      const toastRoot = $('#toast-root');
      if (toastRoot) toastRoot.innerHTML = '';
      toast(result.message, 'success');
      state.selectedSeatNo = null;
      state.promo = null;
      state.pendingSeatNo = null;
      state.checkoutMode = null;
      state.tickets.data = null;
      state.waitlist = null;
      state.stack = null;
      state.history.data = null;
      await refreshAll();
      navigate('book');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // ------------------------------------------------------------------------
  // Fatal errors & boot
  // ------------------------------------------------------------------------

  function renderFatalError(err, retryBoot = false) {
    const app = $('#app');
    if (!app) return;
    app.innerHTML = `
      <section class="card fatal-card">
        <div class="empty-icon">${icon('alert')}</div>
        <h1>${retryBoot ? 'The box office is closed' : 'Could not reach the box office'}</h1>
        <p>${esc(err && err.message ? err.message : 'Something went wrong.')}<br>Make sure the Bookmark'd server is running, then try again.</p>
        <button type="button" class="btn btn-primary" id="retry-boot">${icon('refresh')} Try again</button>
      </section>`;
    const retry = $('#retry-boot');
    if (retry) retry.addEventListener('click', () => window.location.reload());
  }

  function bindLocalDownloads() {
    if (!window.BookmarkdLocal || typeof window.BookmarkdLocal.download !== 'function') return;
    document.addEventListener('click', (event) => {
      const link = event.target.closest('a[href^="/api/"]');
      if (!link) return;
      const href = link.getAttribute('href');
      if (!/^\/api\/tickets\/\d+\/calendar\.ics$/.test(href) && !/^\/api\/export\/(tickets|history)\.csv$/.test(href)) return;
      event.preventDefault();
      try {
        const file = window.BookmarkdLocal.download(href);
        const blob = new Blob([file.text], { type: file.type });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = file.filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
      } catch (err) {
        toast((err && err.message) || 'Download failed.', 'error');
      }
    }, true);
  }

  function bindGlobalEvents() {
    if (state.bound) return;
    state.bound = true;
    window.addEventListener('hashchange', onRouteChange);
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && activeModal) {
        event.preventDefault();
        closeModal();
      }
    });
    setInterval(refreshAgoLabels, 30000);
    window.addEventListener('online', () => scheduleRefresh());
  }

  async function boot() {
    bindGlobalEvents();
    bindLocalDownloads();
    startCountdown();
    try {
      state.event = await api('/api/event');
    } catch (err) {
      renderFatalError(err, true);
      return;
    }
    if (!location.hash) {
      try { history.replaceState(null, '', '#/book'); } catch (e) { /* ignore */ }
    }
    initLiveStream();
    await onRouteChange();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
