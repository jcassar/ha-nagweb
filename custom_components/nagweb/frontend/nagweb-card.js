/* The Nagios card of Home Assistant's nagweb integration: the Nagios Web UI's pages inside a dashboard.
 *
 *   type: custom:nagweb-card
 *   view: overview        # overview | problems | hosts | services (the page it opens on)
 *   state: CRITICAL       # optional, on the hosts or services page: only that state
 *   server: ...           # optional: a config entry ID or title, when there are several Nagios servers
 *   title: ...            # optional: the heading, instead of the server's name
 *
 * The dashboard's visual editor sets all of these (nagweb-card-editor, below); YAML works too.
 *
 * The page's address can open it elsewhere: ?nagweb_view=services&nagweb_state=CRITICAL (also nagweb_q for the search,
 * nagweb_host and nagweb_service for one host or service). Other cards link to it that way, the count tiles of the
 * dashboard in docs/dashboard.md (button-card) for one: tap "Critical", the Services page opens filtered.
 *
 * Its data comes from the integration over the websocket (nagweb/subscribe): every host and service with its
 * output, flags and times, after each poll. The commands are the integration's actions (nagweb.recheck, ...), so
 * Home Assistant and the Nagios server check them exactly as from an automation.
 *
 * Plain JavaScript, no build step and no library: one custom element with a shadow root, drawn again from its
 * state (page, filters, form fields) whenever the data or the state changes. Every value shown goes through esc().
 *
 * MIT License, Copyright (c) 2026 jcassar. https://github.com/jcassar/ha-nagweb
 */

const HOST_STATES = ["UP", "DOWN", "UNREACHABLE", "PENDING"];
const SVC_STATES = ["OK", "WARNING", "CRITICAL", "UNKNOWN", "PENDING"];
const ORDER = { DOWN: 0, CRITICAL: 0, UNREACHABLE: 1, UNKNOWN: 1, WARNING: 2, PENDING: 3, UP: 4, OK: 4 };
const HELP = {
  UP: "Up: the host answers its check.",
  DOWN: "Down: the host's check fails.",
  UNREACHABLE: "Unreachable: a parent host (a switch, a router) is down, so this host cannot be checked.",
  PENDING: "Pending: not checked yet since it was added or Nagios started.",
  OK: "OK: the service's check passes.",
  WARNING: "Warning: past the warning threshold; not failed yet.",
  CRITICAL: "Critical: the check fails or is past its critical threshold.",
  UNKNOWN: "Unknown: the check itself could not run or gave no usable answer (plugin error, timeout).",
};

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** How long ago (or in how long) a Unix time was: "3d 4h", "2h 5m", "12m 5s"; "—" when none. */
function age(t) {
  if (!t) return "—";
  let s = Math.floor(Math.abs(Date.now() / 1000 - t));
  const d = Math.floor(s / 86400); s -= d * 86400;
  const h = Math.floor(s / 3600); s -= h * 3600;
  const m = Math.floor(s / 60); s -= m * 60;
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m ${s}s`;
}

/** A Unix time as "YYYY-MM-DD HH:MM:SS" in the browser's time zone; "—" when none. */
function when(t) {
  if (!t) return "—";
  const d = new Date(t * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

const worst = (a, b) => (ORDER[a.state] ?? 9) - (ORDER[b.state] ?? 9) || (a.last_change || 0) - (b.last_change || 0);

class NagwebCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;            // the latest nagweb/subscribe event
    this._ui = { page: "overview", state: "", q: "", all: false, host: "", service: "", back: null };
    this._form = {};              // the command forms' fields, kept across redraws
    this._open = "";              // the command panel that is open ("ack", "downtime" or "")
    this._msg = null;             // {ok, text} after a command
    this._busy = false;
    this.shadowRoot.addEventListener("click", (e) => this._click(e));
    this.shadowRoot.addEventListener("input", (e) => this._input(e));
    this.shadowRoot.addEventListener("change", (e) => this._input(e));
    this.shadowRoot.addEventListener("submit", (e) => e.preventDefault());
    this._onLocation = () => this._fromUrl();
  }

  /** Opens the page the address asks for (see the top of this file); nothing when it asks for none. */
  _fromUrl() {
    const p = new URLSearchParams(window.location.search);
    const view = p.get("nagweb_view");
    const host = p.get("nagweb_host");
    if (!view && !host) return;
    const key = window.location.search;
    if (key === this._urlSeen) return;   // the same address again (a redraw of the dashboard): keep the user's page
    this._urlSeen = key;
    const service = p.get("nagweb_service") || "";
    if (host) {
      this._ui = { ...this._ui, page: service ? "service" : "host", host, service, state: "", q: "", back: null };
    } else if (["overview", "problems", "hosts", "services"].includes(view)) {
      this._ui = { ...this._ui, page: view, state: (p.get("nagweb_state") || "").toUpperCase(), q: p.get("nagweb_q") || "",
        all: p.get("nagweb_all") === "1", host: "", service: "", back: null };
    }
    this._open = ""; this._msg = null;
    this._draw();
    this.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }

  setConfig(config) {
    const view = config.view || "overview";
    if (!["overview", "problems", "hosts", "services"].includes(view)) {
      throw new Error("view is one of overview, problems, hosts, services");
    }
    this._config = config;
    this._ui.page = view;
    this._ui.state = config.state ? String(config.state).toUpperCase() : "";
    this._urlSeen = null;   // the address, when it names a page, wins over the configured view
    this._draw();
    this._fromUrl();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || this._dark !== !!hass.themes?.darkMode) {
      this._dark = !!hass.themes?.darkMode;
      this._draw();
    }
    if (!this._unsub && !this._subscribing) this._subscribe();
  }

  connectedCallback() {
    if (this._hass && !this._unsub && !this._subscribing) this._subscribe();
    window.addEventListener("location-changed", this._onLocation);
    this._fromUrl();
    // The durations count up between polls.
    this._tick = setInterval(() => this._draw(), 15000);
  }

  disconnectedCallback() {
    clearInterval(this._tick);
    window.removeEventListener("location-changed", this._onLocation);
    if (this._unsub) {
      this._unsub.then((u) => u()).catch(() => {});
      this._unsub = null;
    }
  }

  async _subscribe() {
    this._subscribing = true;
    try {
      this._unsub = this._hass.connection.subscribeMessage((d) => {
        this._data = d;
        this._draw();
      }, { type: "nagweb/subscribe" });
      await this._unsub;
    } catch (err) {
      this._unsub = null;
      this._error = `Cannot read the Nagios data: ${err.message || err.code || err}. Is the integration loaded?`;
      this._draw();
    } finally {
      this._subscribing = false;
    }
  }

  getCardSize() { return 12; }
  getGridOptions() { return { columns: "full" }; }
  static getStubConfig() { return { view: "overview" }; }
  static getConfigElement() { return document.createElement("nagweb-card-editor"); }

  // ---------------------------------------------------------------- the data

  get _server() {
    const all = this._data?.servers || [];
    const want = this._config?.server;
    return (want && all.find((s) => s.entry_id === want || s.title === want)) || all[0] || null;
  }

  // ---------------------------------------------------------------- events

  _go(ui) {
    const back = { ...this._ui };
    this._ui = { ...this._ui, state: "", q: "", ...ui, back: ui.host || ui.service ? back : null };
    this._open = "";
    this._msg = null;
    this._draw();
  }

  _click(e) {
    const el = e.target.closest("[data-act]");
    if (!el || el.disabled) return;
    const d = el.dataset;
    e.preventDefault();
    switch (d.act) {
      case "page": return this._go({ page: d.page, state: d.state || "", all: d.all === "1", host: "", service: "" });
      case "host": return this._go({ page: "host", host: d.h, service: "" });
      case "svc": return this._go({ page: "service", host: d.h, service: d.s });
      case "back": {
        const b = this._ui.back;
        this._ui = b ? { ...b } : { ...this._ui, page: "overview", host: "", service: "" };
        this._open = ""; this._msg = null;
        return this._draw();
      }
      case "all": this._ui.all = d.all === "1"; return this._draw();
      case "clear": this._ui.state = ""; this._ui.q = ""; return this._draw();
      case "panel": this._open = this._open === d.panel ? "" : d.panel; this._msg = null; return this._draw();
      case "more": return this._moreInfo(d.entity);
      case "cmd": return this._command(d.op, d.entity);
      default: return undefined;
    }
  }

  _input(e) {
    const el = e.target;
    if (el.dataset.ui) {
      this._ui[el.dataset.ui] = el.value;
      this._draw({ focus: el.dataset.ui, caret: el.selectionStart });
    } else if (el.dataset.f) {
      this._form[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value;
    }
  }

  _moreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }

  async _command(op, entity) {
    const f = this._form;
    const calls = {
      recheck: ["recheck", {}],
      recheck_all: ["recheck", { all_services: true }],
      ack: ["acknowledge", { comment: (f.ack_comment || "").trim(), sticky: f.ack_sticky !== false,
        notify: f.ack_notify !== false, persistent: !!f.ack_persistent }],
      unack: ["remove_acknowledgement", {}],
      downtime: ["schedule_downtime", { comment: (f.dt_comment || "").trim(), duration: Number(f.dt_minutes || 120),
        include_services: f.dt_services !== false }],
      notify_on: ["enable_notifications", {}],
      notify_off: ["disable_notifications", {}],
    };
    const [service, data] = calls[op];
    if ((op === "ack" || op === "downtime") && !data.comment) {
      this._msg = { ok: false, text: "A comment is required." };
      return this._draw();
    }
    if (op === "downtime" && !(data.duration >= 1)) {
      this._msg = { ok: false, text: "The downtime lasts at least a minute." };
      return this._draw();
    }
    if (op === "downtime" && this._ui.service) delete data.include_services;
    if (op === "notify_off" && !window.confirm("Turn notifications off? Nobody is told when it fails.")) return undefined;
    if (op === "unack" && !window.confirm("Remove the acknowledgement? Notifications resume.")) return undefined;
    this._busy = true; this._draw();
    try {
      await this._hass.callService("nagweb", service, { entity_id: entity, ...data });
      const done = { recheck: "Re-check scheduled", recheck_all: "Re-check of every service scheduled",
        ack: "Problem acknowledged", unack: "Acknowledgement removed", downtime: "Downtime scheduled",
        notify_on: "Notifications on", notify_off: "Notifications off" }[op];
      this._msg = { ok: true, text: `${done}: Nagios applies it within a few seconds.` };
      this._open = "";
      if (op === "ack") { delete f.ack_comment; }
      if (op === "downtime") { delete f.dt_comment; }
    } catch (err) {
      this._msg = { ok: false, text: err.message || String(err) };
    } finally {
      this._busy = false; this._draw();
    }
    return undefined;
  }

  // ---------------------------------------------------------------- pieces

  _state(st) { return `<span class="state ${esc(st)}" title="${esc(HELP[st] || "")}">${esc(st)}</span>`; }

  _flags(r) {
    const f = [];
    if (r.acked) f.push(`<span class="flag" title="Acknowledged: someone is on it; no more notifications until it recovers">ACK</span>`);
    if (r.downtime) f.push(`<span class="flag" title="In scheduled downtime: notifications are held">DOWNTIME</span>`);
    if (r.problem && r.host_problem && !r.acked && !r.downtime) f.push(`<span class="flag" title="Its host is down or unreachable: the host's problem explains this one">HOST DOWN</span>`);
    if (!r.notifications) f.push(`<span class="flag off" title="Notifications are turned off">NOTIF OFF</span>`);
    if (!r.active_checks) f.push(`<span class="flag off" title="Active checks are turned off: the state is not refreshed">CHECKS OFF</span>`);
    if (r.flapping) f.push(`<span class="flag off" title="Flapping: the state changes too often; notifications are held">FLAPPING</span>`);
    if (r.problem && !r.hard) f.push(`<span class="flag" title="Soft state: Nagios re-checks before it calls it a hard problem and notifies">SOFT ${esc(r.attempt)}/${esc(r.max_attempts)}</span>`);
    return f.join("");
  }

  _hlink(h) { return `<a href="#" data-act="host" data-h="${esc(h)}">${esc(h)}</a>`; }
  _slink(h, s) { return `<a href="#" data-act="svc" data-h="${esc(h)}" data-s="${esc(s)}">${esc(s)}</a>`; }

  _svcTable(rows, showHost = true, empty = "No service.") {
    const head = `${showHost ? "<th>Host</th>" : ""}<th>Service</th><th>State</th><th title="How long it has been in this state">Duration</th><th>Last check</th><th>Status information</th>`;
    const body = rows.length ? rows.map((s) => `
      <tr class="p-${esc(s.state)} click" data-act="svc" data-h="${esc(s.host)}" data-s="${esc(s.service)}">
        ${showHost ? `<td class="nw">${this._hlink(s.host)}</td>` : ""}
        <td><b>${this._slink(s.host, s.service)}</b></td>
        <td class="nw">${this._state(s.state)}${this._flags(s)}</td>
        <td class="nw small">${age(s.last_change)}</td>
        <td class="nw small">${when(s.last_check)}</td>
        <td class="out">${esc(s.output)}</td></tr>`).join("")
      : `<tr><td colspan="${showHost ? 6 : 5}" class="empty">${esc(empty)}</td></tr>`;
    return `<div class="wrap"><table class="list"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  _hostTable(rows, empty = "No host.") {
    const body = rows.length ? rows.map((h) => `
      <tr class="p-${esc(h.state)} click" data-act="host" data-h="${esc(h.host)}">
        <td class="nw"><b>${this._hlink(h.host)}</b>${h.address ? `<div class="muted small mono">${esc(h.address)}</div>` : ""}</td>
        <td class="nw">${this._state(h.state)}${this._flags(h)}</td>
        <td class="nw small">${age(h.last_change)}</td>
        <td class="nw small">${when(h.last_check)}</td>
        <td class="out">${esc(h.output)}</td></tr>`).join("")
      : `<tr><td colspan="5" class="empty">${esc(empty)}</td></tr>`;
    return `<div class="wrap"><table class="list"><thead><tr><th>Host</th><th>State</th><th title="How long it has been in this state">Duration</th><th>Last check</th><th>Status information</th></tr></thead><tbody>${body}</tbody></table></div>`;
  }

  _filter(states, placeholder, shown, total, noun) {
    const { state, q } = this._ui;
    return `<div class="pagehead"><div><h1>${noun[0].toUpperCase()}${noun.slice(1)}</h1><div class="sub">${shown} of ${total} ${noun}.</div></div></div>
      <form class="filter">
        <select data-ui="state" aria-label="State"><option value="">every state</option>
          ${states.map((st) => `<option${state === st ? " selected" : ""}>${st}</option>`).join("")}</select>
        <input type="search" data-ui="q" value="${esc(q)}" placeholder="${esc(placeholder)}" aria-label="Search">
        ${state || q ? `<a href="#" data-act="clear">clear</a>` : ""}
      </form>`;
  }

  _match(r, q, keys) {
    if (!q) return true;
    const n = q.toLowerCase();
    return keys.some((k) => String(r[k] ?? "").toLowerCase().includes(n));
  }

  // ---------------------------------------------------------------- pages

  _overview(sv) {
    const c = sv.counts || {};
    const tiles = (states, counts, page) => `<div class="tiles">${states.map((st) => `
      <a href="#" class="tile ${counts?.[st] ? esc(st) : ""}" data-act="page" data-page="${page}" data-state="${st}" title="${esc(HELP[st])}">
        <div class="n">${esc(counts?.[st] ?? 0)}</div><div class="l">${st.toLowerCase()}</div></a>`).join("")}</div>`;
    const ph = sv.hosts.filter((h) => h.problem && !h.handled).sort(worst);
    const ps = sv.services.filter((s) => s.problem && !s.handled).sort(worst);
    return `<div class="pagehead"><div><h1>Overview</h1><div class="sub">Every host and service Nagios checks, by state; below, the problems nobody has handled yet.</div></div>
        <div class="actions"><a href="#" class="btn" data-act="page" data-page="problems" data-all="1">All problems</a></div></div>
      <h2 class="sec">Hosts</h2>${tiles(HOST_STATES, c.hosts, "hosts")}
      <h2 class="sec">Services</h2>${tiles(SVC_STATES, c.services, "services")}
      <h2 class="sec">Unhandled host problems</h2>${this._hostTable(ph, "No host down or unreachable that is not handled.")}
      <h2 class="sec">Unhandled service problems</h2>${this._svcTable(ps, true, "No service problem that is not handled.")}
      <p class="hint">Handled: acknowledged, in a scheduled downtime, or (a service) on a host that is down. <a href="#" data-act="page" data-page="problems" data-all="1">Show them too</a>.</p>`;
  }

  _problems(sv) {
    const all = this._ui.all;
    const ph = sv.hosts.filter((h) => h.problem && (all || !h.handled)).sort(worst);
    const ps = sv.services.filter((s) => s.problem && (all || !s.handled)).sort(worst);
    return `<div class="pagehead"><div><h1>Problems</h1><div class="sub">${all ? "Every problem, handled or not." : "The problems nobody has handled yet: not acknowledged, not in downtime."} Worst first, then oldest.</div></div>
        <div class="actions seg"><a href="#" class="btn${all ? "" : " on"}" data-act="all" data-all="0">Unhandled</a><a href="#" class="btn${all ? " on" : ""}" data-act="all" data-all="1">All</a></div></div>
      <h2 class="sec">Hosts (${ph.length})</h2>${this._hostTable(ph, "No host problem.")}
      <h2 class="sec">Services (${ps.length})</h2>${this._svcTable(ps, true, "No service problem.")}`;
  }

  _hosts(sv) {
    const { state, q } = this._ui;
    const rows = sv.hosts.filter((h) => (!state || h.state === state) && this._match(h, q, ["host", "alias", "address", "output"]));
    const counts = {};
    for (const s of sv.services) (counts[s.host] ||= {})[s.state] = (counts[s.host][s.state] || 0) + 1;
    const body = rows.length ? rows.map((h) => `
      <tr class="p-${esc(h.state)} click" data-act="host" data-h="${esc(h.host)}">
        <td class="nw"><b>${this._hlink(h.host)}</b>${h.alias && h.alias !== h.host ? `<div class="muted small">${esc(h.alias)}</div>` : ""}</td>
        <td class="mono small">${esc(h.address)}</td>
        <td class="nw">${this._state(h.state)}${this._flags(h)}</td>
        <td class="nw small">${age(h.last_change)}</td>
        <td><span class="counts">${["CRITICAL", "WARNING", "UNKNOWN", "PENDING", "OK"].filter((st) => counts[h.host]?.[st])
          .map((st) => `<span class="state ${st}">${counts[h.host][st]} ${st.toLowerCase()}</span>`).join("")}</span></td>
        <td class="out">${esc(h.output)}</td></tr>`).join("")
      : `<tr><td colspan="6" class="empty">No host matches.</td></tr>`;
    return `${this._filter(HOST_STATES, "name, address or output", rows.length, sv.hosts.length, "hosts")}
      <div class="wrap"><table class="list"><thead><tr><th>Host</th><th>Address</th><th>State</th><th title="How long it has been in this state">Duration</th><th>Services</th><th>Status information</th></tr></thead><tbody>${body}</tbody></table></div>`;
  }

  _services(sv) {
    const { state, q } = this._ui;
    const rows = sv.services.filter((s) => (!state || s.state === state) && this._match(s, q, ["host", "service", "output"]));
    return `${this._filter(SVC_STATES, "host, service or output", rows.length, sv.services.length, "services")}
      ${this._svcTable(rows, true, "No service matches.")}`;
  }

  _commands(sv, r, isHost) {
    if (!sv.can_command) {
      return `<p class="hint">This server's token is a viewer token: it reads only. Use an operator token for the commands.</p>`;
    }
    const f = this._form;
    const what = isHost ? "host" : "service";
    const dis = this._busy ? " disabled" : "";
    const ent = esc(r.entity || "");
    const chk = (k, def) => (f[k] ?? def ? " checked" : "");
    const btn = (op, label, cls = "", title = "") =>
      `<button class="btn ${cls}" data-act="cmd" data-op="${op}" data-entity="${ent}"${title ? ` title="${esc(title)}"` : ""}${dis}>${label}</button>`;
    let html = `<section class="panel"><header><h2>Commands</h2><span class="sub">Sent through Home Assistant's nagweb actions; Nagios applies them within a few seconds. Each one is in the server's audit log.</span></header><div class="cmds">`;
    html += btn("recheck", "↻ Re-check now", "primary", `Run the ${what}'s check now, whatever its schedule`);
    if (isHost) html += btn("recheck_all", "↻ Re-check all services", "", "Run every service check of this host now");
    if (r.problem && !r.acked) {
      html += `<details class="cmd"${this._open === "ack" ? " open" : ""}><summary data-act="panel" data-panel="ack">✓ Acknowledge</summary><form>
        <label class="f">Comment (who is on it, what is being done) <input type="text" data-f="ack_comment" maxlength="255" value="${esc(f.ack_comment || "")}"></label>
        <label class="c"><input type="checkbox" data-f="ack_sticky"${chk("ack_sticky", true)}> Sticky <span class="hint">stays until it is OK again, not only until the state changes</span></label><br>
        <label class="c"><input type="checkbox" data-f="ack_notify"${chk("ack_notify", true)}> Notify the contacts that it is acknowledged</label><br>
        <label class="c"><input type="checkbox" data-f="ack_persistent"${chk("ack_persistent", false)}> Keep the comment after it recovers</label><br>
        ${btn("ack", "Acknowledge", "primary")}</form></details>`;
    }
    if (r.acked) html += btn("unack", "Remove acknowledgement");
    html += `<details class="cmd"${this._open === "downtime" ? " open" : ""}><summary data-act="panel" data-panel="downtime">⏸ Schedule downtime</summary><form>
        <div class="row"><label class="f">From now, for (minutes) <input type="number" data-f="dt_minutes" min="1" max="527040" value="${esc(f.dt_minutes ?? 120)}"></label></div>
        ${isHost ? `<label class="c"><input type="checkbox" data-f="dt_services"${chk("dt_services", true)}> Its services too</label>` : ""}
        <label class="f">Comment (why) <input type="text" data-f="dt_comment" maxlength="255" value="${esc(f.dt_comment || "")}"></label>
        ${btn("downtime", "Schedule downtime", "primary")}</form></details>`;
    html += r.notifications ? btn("notify_off", "Turn notifications off") : btn("notify_on", "Turn notifications on");
    html += `</div></section>`;
    return html;
  }

  _detail(sv, r, isHost) {
    const host = sv.hosts.find((h) => h.host === r.host);
    const title = isHost ? r.host : r.service;
    const sub = isHost
      ? `${r.alias && r.alias !== r.host ? `${esc(r.alias)} · ` : ""}<span class="mono">${esc(r.address || "")}</span>`
      : `on ${this._hlink(r.host)} ${host ? this._state(host.state) : ""}`;
    const msg = this._msg ? `<div class="${this._msg.ok ? "msg" : "err"}">${esc(this._msg.text)}</div>` : "";
    let html = `<div class="pagehead"><div><h1>${esc(title)} ${this._state(r.state)}${this._flags(r)}</h1><div class="sub">${sub}</div></div>
      <div class="actions">${r.entity ? `<a href="#" class="btn" data-act="more" data-entity="${esc(r.entity)}" title="Its history and settings in Home Assistant">In Home Assistant</a>` : ""}
        <a href="#" class="btn" data-act="back">← Back</a></div></div>${msg}
      <div class="grid">
        <section class="panel span-7"><header><h2>Status</h2></header><p class="out">${esc(r.output)}</p>
          ${r.long_output ? `<pre>${esc(r.long_output)}</pre>` : ""}</section>
        <section class="panel span-5"><header><h2>Check</h2></header><table class="kv plain">
          <tr><th>In this state for</th><td>${age(r.last_change)} (since ${when(r.last_change)})</td></tr>
          <tr><th>State type</th><td>${r.hard ? "hard" : "soft"}, attempt ${esc(r.attempt)} of ${esc(r.max_attempts)}</td></tr>
          <tr><th>Last check</th><td>${when(r.last_check)}</td></tr>
          <tr><th>Next check</th><td>${r.active_checks ? when(r.next_check) : "active checks off"}</td></tr>
          <tr><th>Notifications</th><td>${r.notifications ? "on" : "off"}</td></tr>
          ${isHost && r.groups?.length ? `<tr><th>Host groups</th><td>${r.groups.map(esc).join(", ")}</td></tr>` : ""}
        </table></section></div>`;
    html += this._commands(sv, r, isHost);
    if (isHost) {
      const svcs = sv.services.filter((s) => s.host === r.host);
      html += `<h2 class="sec">Services (${svcs.length})</h2>${this._svcTable(svcs, false, "This host has no service.")}`;
    }
    return html;
  }

  // ---------------------------------------------------------------- drawing

  _draw(opts = {}) {
    if (!this._config) return;
    // Whoever is typing keeps their field, caret and all, across the redraw.
    const active = this.shadowRoot.activeElement;
    if (!opts.focus && active && (active.dataset.ui || active.dataset.f)) {
      opts = { focus: active.dataset.ui || active.dataset.f, caret: active.selectionStart };
    }
    const sv = this._server;
    const ui = this._ui;
    let body;
    if (this._error && !this._data) {
      body = `<div class="err">${esc(this._error)}</div>`;
    } else if (!this._data) {
      body = `<div class="empty">Reading Nagios…</div>`;
    } else if (!sv) {
      body = `<div class="empty">No Nagios server is set up: add the Nagios Web UI integration first.</div>`;
    } else if (ui.page === "host" || ui.page === "service") {
      const r = ui.page === "host"
        ? sv.hosts.find((h) => h.host === ui.host)
        : sv.services.find((s) => s.host === ui.host && s.service === ui.service);
      body = r ? this._detail(sv, r, ui.page === "host")
        : `<div class="empty">Nagios no longer lists ${esc(ui.service || ui.host)}. <a href="#" data-act="back">← Back</a></div>`;
    } else {
      body = { overview: () => this._overview(sv), problems: () => this._problems(sv), hosts: () => this._hosts(sv),
        services: () => this._services(sv) }[ui.page]();
    }
    const tab = (page, label) =>
      `<a href="#" class="btn${ui.page === page ? " on" : ""}" data-act="page" data-page="${page}">${label}</a>`;
    const banner = !sv ? "" : !sv.available
      ? `<div class="strip stale"><span class="v bad">Cannot reach the Nagios server: the states shown are the last ones read.</span></div>`
      : sv.error ? `<div class="strip stale"><span class="v bad">${esc(sv.error)}</span></div>`
        : sv.stale ? `<div class="strip stale"><span class="v bad">Nagios has stopped updating its status: the states shown may be out of date.</span></div>` : "";
    const head = sv ? `<header class="top"><div class="head"><div class="t"><h1>${esc(this._config.title || sv.title)}</h1>
        <div class="sub">${sv.hosts.length} hosts · ${sv.services.length} services${sv.version ? ` · server ${esc(sv.version)}` : ""}</div></div>
        <nav class="seg">${tab("overview", "Overview")}${tab("problems", "Problems")}${tab("hosts", "Hosts")}${tab("services", "Services")}</nav></div>${banner}</header>` : "";
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card class="${this._dark ? "dark" : ""}">${head}<main>${body}</main></ha-card>`;
    if (opts.focus) {
      const el = this.shadowRoot.querySelector(`[data-ui="${opts.focus}"], [data-f="${opts.focus}"]`);
      if (el) {
        el.focus();
        if (opts.caret != null && ["text", "search"].includes(el.type)) el.setSelectionRange(opts.caret, opts.caret);
      }
    }
  }
}

/* The Nagios Web UI's look: blue table heads, state pills in the Nagios colours, a coloured edge on problem rows. */
const STYLE = `
:host { display: block; }
ha-card { --blue: #085DAD; --blue-ink: #085DAD; --green: #8CC739; --green-ink: #4c7f12;
  --ink: #222222; --body: #333333; --grey: #5f6670; --faint: #8b929b; --rule: #E5E5E5; --mist: #E8ECF5; --pale: #F7F9FC;
  --card: #ffffff; --field: #ffffff; --warn: #9a5b00; --warn-bg: #fff3dc; --warn-line: #f0c070; --crit: #c62828;
  --crit-bg: #fdecea; --crit-line: #ef9a9a; --ok-bg: #eef7e2; --purple: #7a4fb0;
  --mono: Consolas, "Cascadia Mono", ui-monospace, monospace;
  background: var(--card); color: var(--body); font: 14px/1.5 Inter, "Segoe UI", system-ui, -apple-system, Roboto, Helvetica, Arial, sans-serif;
  overflow: hidden; }
ha-card.dark { --blue-ink: #7fb2ec; --green-ink: #a6d86a; --ink: #e8eaee; --body: #d5d9df; --grey: #a3abb6; --faint: #78808b;
  --rule: #2c3138; --mist: #1d2530; --pale: #151a21; --card: #151a21; --field: #0f1318; --warn: #f2b45a; --warn-bg: #2d2414;
  --warn-line: #7a5a22; --crit: #ff8a80; --crit-bg: #331a1a; --crit-line: #7a3030; --ok-bg: #1b2a12; }
* { box-sizing: border-box; }
button, input, select { font: inherit; color: inherit; }
h1, h2 { color: var(--blue-ink); margin: 0; line-height: 1.25; }
h2 { font-size: 15px; }
a { color: var(--blue-ink); }
.mono { font-family: var(--mono); } .muted { color: var(--grey); } .small { font-size: 12px; } .nw { white-space: nowrap; }
header.top { border-bottom: 1px solid var(--rule); }
.head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 10px 16px; }
.head .t { margin-right: auto; min-width: 0; } .head h1 { font-size: 18px; } .head .sub { font-size: 12px; color: var(--grey); }
.strip { padding: 6px 16px 8px; border-top: 1px solid var(--rule); font-size: 13px; }
.strip.stale { background: var(--crit-bg); } .strip .v.bad { color: var(--crit); font-weight: 600; }
main { padding: 14px 16px 16px; container-type: inline-size; }
.btn { border: 1px solid var(--rule); background: var(--card); border-radius: 7px; padding: 5px 11px; cursor: pointer;
  line-height: 1.3; white-space: nowrap; text-decoration: none; color: var(--body); display: inline-block; }
.btn:hover:not(:disabled) { border-color: var(--blue-ink); }
.btn:disabled { opacity: .45; cursor: default; }
.btn.primary, .btn.on { background: var(--blue); border-color: var(--blue); color: #fff; }
.seg { display: inline-flex; }
.seg .btn { border-radius: 0; margin-left: -1px; }
.seg .btn:first-child { border-radius: 7px 0 0 7px; margin-left: 0; } .seg .btn:last-child { border-radius: 0 7px 7px 0; }
.pagehead { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin: 2px 0 12px; }
.pagehead h1 { font-size: 20px; } .pagehead .sub { color: var(--grey); font-size: 13px; }
.actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
h2.sec { margin: 18px 0 8px; }
.hint { font-size: 12px; color: var(--faint); }
.empty { color: var(--grey); padding: 18px; text-align: center; }
.msg, .err { margin: 0 0 12px; font-size: 13px; padding: 8px 12px; border-radius: 8px; }
.msg { background: var(--ok-bg); color: var(--green-ink); }
.err { background: var(--crit-bg); color: var(--crit); border: 1px solid var(--crit-line); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; margin-bottom: 12px; }
.tile { background: var(--card); border: 1px solid var(--rule); border-radius: 10px; padding: 10px 14px; border-top: 3px solid var(--rule);
  text-decoration: none; display: block; }
a.tile:hover { border-color: var(--blue-ink); }
.tile .n { font-size: 24px; font-weight: 700; color: var(--ink); font-variant-numeric: tabular-nums; }
.tile .l { font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: var(--grey); }
.tile.DOWN, .tile.CRITICAL { border-top-color: var(--crit); } .tile.WARNING { border-top-color: #e0a100; }
.tile.UNREACHABLE, .tile.UNKNOWN { border-top-color: var(--purple); } .tile.UP, .tile.OK { border-top-color: var(--green); }
.tile.PENDING { border-top-color: var(--faint); }
.wrap { overflow-x: auto; border: 1px solid var(--rule); border-radius: 10px; }
table.list { border-collapse: collapse; width: 100%; font-size: 13px; background: var(--card); }
table.list th { background: var(--blue); color: #fff; text-align: left; font-weight: 600; padding: 5px 9px; }
table.list td { border-bottom: 1px solid var(--rule); padding: 6px 9px; vertical-align: top; }
table.list tr:last-child td { border-bottom: 0; }
table.list tr:hover td { background: var(--pale); }
tr.click { cursor: pointer; }
th[title] { cursor: help; text-decoration: underline dotted rgba(255,255,255,.6); text-underline-offset: 3px; }
.state { display: inline-block; min-width: 76px; text-align: center; padding: 1px 8px; border-radius: 99px;
  font-size: 11px; font-weight: 700; letter-spacing: .03em; white-space: nowrap; cursor: help; }
.state.UP, .state.OK { background: var(--ok-bg); color: var(--green-ink); border: 1px solid var(--green); }
.state.WARNING { background: var(--warn-bg); color: var(--warn); border: 1px solid var(--warn-line); }
.state.CRITICAL, .state.DOWN { background: var(--crit); color: #fff; }
.state.UNREACHABLE, .state.UNKNOWN { background: var(--purple); color: #fff; }
.state.PENDING { background: var(--mist); color: var(--grey); }
tr.p-CRITICAL td:first-child, tr.p-DOWN td:first-child { box-shadow: inset 4px 0 var(--crit); }
tr.p-WARNING td:first-child { box-shadow: inset 4px 0 #e0a100; }
tr.p-UNKNOWN td:first-child, tr.p-UNREACHABLE td:first-child { box-shadow: inset 4px 0 var(--purple); }
.flag { display: inline-block; font-size: 10px; font-weight: 700; padding: 0 6px; border-radius: 4px; margin-left: 4px;
  background: var(--mist); color: var(--blue-ink); vertical-align: 1px; }
.flag.off { background: var(--warn-bg); color: var(--warn); }
.out { font-family: var(--mono); font-size: 12px; overflow-wrap: anywhere; color: var(--ink); }
.counts { display: inline-flex; gap: 4px; flex-wrap: wrap; } .counts .state { min-width: 0; }
form.filter { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 0 0 10px; }
select, input[type="search"], input[type="text"], input[type="number"] { background: var(--field); border: 1px solid var(--rule);
  border-radius: 6px; padding: 6px 8px; color: var(--ink); }
input[type="search"] { min-width: 220px; }
.grid { display: grid; gap: 12px; grid-template-columns: repeat(12, minmax(0, 1fr)); margin-bottom: 12px; }
.span-7 { grid-column: span 7; } .span-5 { grid-column: span 5; }
@container (max-width: 700px) { .grid > * { grid-column: span 12 !important; } }
.panel { background: var(--card); border: 1px solid var(--rule); border-radius: 10px; padding: 12px 14px; min-width: 0; margin-bottom: 12px; }
.grid .panel { margin-bottom: 0; }
.panel > header { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.panel > header .sub { color: var(--grey); font-size: 12px; }
table.kv { border-collapse: collapse; width: 100%; font-size: 13px; }
table.kv.plain th { background: none; color: var(--grey); font-weight: 500; padding: 3px 12px 3px 0; white-space: nowrap; width: 1%; text-align: left; vertical-align: top; }
table.kv td { padding: 3px 0; }
pre { font: 12px/1.45 var(--mono); white-space: pre-wrap; word-break: break-all; background: var(--pale);
  border: 1px solid var(--rule); border-radius: 6px; padding: 6px 9px; margin: 6px 0; color: var(--ink); }
.cmds { display: flex; gap: 8px; flex-wrap: wrap; align-items: flex-start; }
details.cmd > summary { list-style: none; border: 1px solid var(--rule); background: var(--card); border-radius: 7px; padding: 5px 11px; cursor: pointer; }
details.cmd > summary::-webkit-details-marker { display: none; }
details.cmd > summary:hover { border-color: var(--blue-ink); }
details.cmd[open] { flex-basis: 100%; }
details.cmd[open] > summary { background: var(--blue); border-color: var(--blue); color: #fff; display: inline-block; }
details.cmd form { border: 1px solid var(--rule); border-radius: 8px; padding: 8px 12px; margin-top: 6px; background: var(--pale); }
details.cmd input[type="text"] { width: 100%; }
label.f { display: flex; flex-direction: column; gap: 3px; font-size: 13px; color: var(--grey); margin: 8px 0; }
label.c { display: inline-flex; align-items: center; gap: 6px; margin: 3px 14px 3px 0; color: var(--body); }
.row { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; }
`;

/* The nagweb icon as an icon set, for a dashboard's or a card's icon: nagweb:logo. One colour, as every icon in
   Home Assistant, which follows the theme: the screen, the monitoring pulse with its bolt, the plug and the stand. */
const NAGWEB_ICONS = {
  logo: "M1.96,3.04 1.56,3.36 1.24,3.76 1.00,4.21 0.85,4.69 0.80,5.20 0.80,16.00 0.85,16.51 1.00,16.99 1.24,17.44 1.56,17.84 1.96,18.16 2.41,18.40 2.89,18.55 3.40,18.60 10.20,18.60 10.20,20.00 7.60,20.00 7.22,20.08 6.89,20.29 6.68,20.62 6.60,21.00 6.68,21.38 6.89,21.71 7.04,21.83 7.40,21.98 7.60,22.00 16.40,22.00 16.60,21.98 16.96,21.83 17.23,21.56 17.38,21.20 17.38,20.80 17.23,20.44 17.11,20.29 16.78,20.08 16.40,20.00 13.80,20.00 13.80,18.60 17.05,18.60 17.05,17.85 17.11,17.55 17.26,17.27 17.40,17.12 17.56,17.00 10.53,17.00 14.67,11.30 17.00,11.30 17.23,11.24 17.41,11.09 17.56,10.87 17.93,11.87 18.02,12.03 18.17,12.14 18.34,12.20 18.52,12.18 18.69,12.11 18.82,11.98 19.27,11.30 20.40,11.30 20.59,11.26 20.75,11.15 20.86,10.99 20.90,10.80 20.86,10.61 20.75,10.45 20.59,10.34 20.40,10.30 19.00,10.30 18.84,10.33 18.70,10.40 18.53,10.60 18.17,9.63 18.08,9.47 17.94,9.36 17.76,9.30 17.58,9.31 17.42,9.39 17.29,9.51 16.74,10.30 15.39,10.30 15.90,9.60 14.10,9.60 16.40,4.60 12.20,4.60 10.08,10.30 9.10,10.30 8.93,10.33 8.78,10.42 8.67,10.55 8.44,10.95 7.88,9.15 7.78,8.98 7.63,8.86 7.45,8.80 7.25,8.82 7.08,8.91 6.96,9.06 6.30,10.30 3.60,10.30 3.41,10.34 3.25,10.45 3.14,10.61 3.10,10.80 3.14,10.99 3.25,11.15 3.41,11.26 3.60,11.30 6.60,11.30 6.78,11.27 6.93,11.18 7.04,11.04 7.28,10.59 7.82,12.35 7.91,12.52 8.06,12.64 8.25,12.70 8.44,12.68 8.61,12.59 8.73,12.45 9.39,11.30 9.71,11.30 9.30,12.40 11.40,12.40 10.09,17.00 3.60,17.00 3.37,16.98 3.14,16.91 2.93,16.80 2.75,16.65 2.60,16.47 2.49,16.26 2.42,16.03 2.40,15.80 2.40,5.40 2.42,5.17 2.49,4.94 2.60,4.73 2.75,4.55 2.93,4.40 3.14,4.29 3.37,4.22 3.60,4.20 20.40,4.20 20.63,4.22 20.86,4.29 21.07,4.40 21.25,4.55 21.40,4.73 21.51,4.94 21.58,5.17 21.60,5.40 21.60,15.80 21.58,16.03 21.51,16.26 21.40,16.47 21.25,16.65 21.07,16.80 20.86,16.91 20.63,16.98 20.43,17.00 20.64,17.16 20.79,17.35 21.90,17.35 22.11,17.39 22.33,17.55 22.41,17.69 22.45,17.83 22.76,17.44 23.00,16.99 23.15,16.51 23.20,16.00 23.20,5.20 23.15,4.69 23.00,4.21 22.76,3.76 22.44,3.36 22.04,3.04 21.59,2.80 21.11,2.65 20.60,2.60 3.40,2.60 2.89,2.65 2.41,2.80ZM20.39,17.80 20.25,17.55 20.00,17.41 18.10,17.40 17.82,17.48 17.68,17.62 17.60,17.90 17.60,19.50 17.68,19.78 17.82,19.92 18.00,19.99 19.90,20.00 20.09,19.96 20.25,19.85 20.36,19.69 20.40,19.50 21.90,19.50 21.90,19.00 20.40,19.00 20.40,18.40 21.90,18.40 21.90,17.90 20.40,17.90Z",
};
window.customIcons = window.customIcons || {};
window.customIcons.nagweb = {
  getIcon: async (name) => ({ path: NAGWEB_ICONS[name] || NAGWEB_ICONS.logo, viewBox: "0 0 24 24" }),
  getIconList: async () => Object.keys(NAGWEB_ICONS).map((name) => ({ name })),
};


// ------------------------------------------------------------------ the visual editor

const VIEW_LABELS = { overview: "Overview", problems: "Problems", hosts: "Hosts", services: "Services" };
const EDITOR_LABELS = {
  server: "Nagios server",
  view: "Opens on",
  state: "Only this state",
  title: "Title",
};
const EDITOR_HELP = {
  server: "Needed only when several Nagios servers are set up; empty means the first one.",
  view: "The page shown when the dashboard opens. Links (?nagweb_view=...) and taps still go to the others.",
  state: "Filters the list to one state; empty shows them all.",
  title: "Shown instead of the server's name.",
};

class NagwebCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._form) this._form.hass = hass;
    else this._render();
  }

  _schema(view) {
    const schema = [
      { name: "server", selector: { config_entry: { integration: "nagweb" } } },
      { name: "view", required: true, selector: { select: { mode: "dropdown",
        options: Object.entries(VIEW_LABELS).map(([value, label]) => ({ value, label })) } } },
    ];
    const states = view === "hosts" ? HOST_STATES : view === "services" ? SVC_STATES : null;
    if (states) {
      schema.push({ name: "state", selector: { select: { mode: "dropdown",
        options: states.map((st) => ({ value: st, label: HELP[st] ? HELP[st].split(":")[0] : st })) } } });
    }
    schema.push({ name: "title", selector: { text: {} } });
    return schema;
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (s) => EDITOR_LABELS[s.name] || s.name;
      this._form.computeHelper = (s) => EDITOR_HELP[s.name] || "";
      this._form.addEventListener("value-changed", (ev) => this._changed(ev.detail.value));
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    const data = { view: "overview", ...this._config };
    if (data.state) data.state = String(data.state).toUpperCase();
    this._form.data = data;
    this._form.schema = this._schema(this._config.view || "overview");
  }

  _changed(value) {
    const config = { ...value };   // the form's whole data: a cleared field is left out of it
    const view = config.view || "overview";
    const states = view === "hosts" ? HOST_STATES : view === "services" ? SVC_STATES : [];
    if (!states.includes(config.state)) delete config.state;
    for (const k of ["server", "state", "title"]) if (config[k] === "" || config[k] == null) delete config[k];
    this._config = config;
    this._render();
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

if (!customElements.get("nagweb-card-editor")) customElements.define("nagweb-card-editor", NagwebCardEditor);
if (!customElements.get("nagweb-card")) {
  customElements.define("nagweb-card", NagwebCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "nagweb-card",
    name: "Nagios",
    description: "The Nagios Web UI's overview, problems, hosts and services, with the commands.",
    preview: true,
    documentationURL: "https://github.com/jcassar/ha-nagweb/blob/main/docs/dashboard.md",
  });
}
