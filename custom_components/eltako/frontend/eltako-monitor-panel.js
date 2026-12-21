// Eltako telegram monitor - admin panel of the Eltako integration.
// Plain web component, no build step. Talks to the integration via the
// websocket commands in monitor.py (eltako/monitor/*).

const MAX_ROWS = 1000;          // telegrams kept in the browser
const RENDER_ROWS = 300;        // rows rendered in the table
const OVERVIEW_INTERVAL = 2000; // ms

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function ago(ts, now) {
  if (!ts) return "–";
  const s = Math.max(0, Math.round(now - ts));
  if (s < 5) return "gerade eben";
  if (s < 60) return `vor ${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `vor ${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return `vor ${h} h ${m % 60} min`;
  return `vor ${Math.floor(h / 24)} d`;
}

function clock(ts) {
  const d = new Date(ts * 1000);
  const p = (n, l = 2) => String(n).padStart(l, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}

const BUS_TYPES = {
  EltakoDiscoveryReply: "Geräte-Antwort (Discovery)",
  EltakoDiscoveryRequest: "Discovery-Anfrage",
  EltakoMemoryResponse: "Speicher-Antwort",
  EltakoMemoryRequest: "Speicher-Anfrage",
  EltakoBusLock: "Bus gesperrt",
  EltakoBusUnlock: "Bus freigegeben",
};

const fmt = (n) => (n ?? 0).toLocaleString("de-DE");

function decodedText(dec) {
  if (!dec) return "";
  return Object.entries(dec)
    .map(([k, v]) => `${k}=${v}`)
    .join(" · ");
}

function positionsText(list) {
  // [1,2,3,5,6,9] -> "1–3, 5–6, 9"
  if (!list || !list.length) return "–";
  const out = [];
  let start = list[0], prev = list[0];
  for (const n of list.slice(1).concat([null])) {
    if (n !== null && n === prev + 1) { prev = n; continue; }
    out.push(start === prev ? `${start}` : `${start}–${prev}`);
    start = prev = n;
  }
  return out.join(", ");
}

const STYLE = `
  :host { display: block; height: 100%; background: var(--primary-background-color); color: var(--primary-text-color);
          font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  .toolbar { display: flex; align-items: center; height: var(--header-height, 56px); padding: 0 12px 0 4px; gap: 4px;
             background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff);
             border-bottom: var(--app-header-border-bottom, none); box-sizing: border-box; }
  .toolbar .title { font-size: 20px; font-weight: 400; margin-left: 12px; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .toolbar .live { font-size: 12px; opacity: .85; display: flex; align-items: center; gap: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--success-color, #43a047); display: inline-block; }
  .dot.off { background: var(--error-color, #db4437); }
  .dot.paused { background: var(--warning-color, #ffa600); }
  .tabs { display: flex; gap: 0; background: var(--app-header-background-color, var(--primary-color)); padding: 0 8px; }
  .tab { appearance: none; border: 0; background: none; color: var(--app-header-text-color, #fff); opacity: .7; cursor: pointer;
         font: inherit; font-size: 14px; font-weight: 500; letter-spacing: .4px; padding: 12px 16px; border-bottom: 2px solid transparent;
         text-transform: uppercase; }
  .tab[aria-selected="true"] { opacity: 1; border-bottom-color: var(--app-header-text-color, #fff); }
  .content { padding: 16px; max-width: 1400px; margin: 0 auto; box-sizing: border-box; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 16px; }
  :host([narrow]) .grid { grid-template-columns: 1fr; }
  :host([narrow]) .content { padding: 8px; }
  .card { background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: var(--ha-card-border-radius, 12px);
          border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0)); box-shadow: var(--ha-card-box-shadow, none);
          overflow: hidden; }
  .card-head { display: flex; align-items: flex-start; gap: 12px; padding: 16px 16px 8px; }
  .card-head .names { flex: 1; min-width: 0; }
  .card-head h2 { margin: 0; font-size: 18px; font-weight: 500; line-height: 1.3; }
  .sub { color: var(--secondary-text-color); font-size: 13px; margin-top: 2px; word-break: break-all; }
  .chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 500; padding: 4px 10px; border-radius: 16px;
          white-space: nowrap; background: rgba(var(--rgb-success-color, 67,160,71), .15); color: var(--success-color, #43a047); }
  .chip.off { background: rgba(var(--rgb-error-color, 219,68,55), .15); color: var(--error-color, #db4437); }
  .metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px; background: var(--divider-color, #e0e0e0);
             border-top: 1px solid var(--divider-color, #e0e0e0); border-bottom: 1px solid var(--divider-color, #e0e0e0); }
  .metric { background: var(--ha-card-background, var(--card-background-color, #fff)); padding: 12px 16px; min-width: 0; }
  .metric .v { font-size: 22px; font-weight: 400; line-height: 1.2; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .metric .l { font-size: 12px; color: var(--secondary-text-color); margin-top: 2px; }
  .section { padding: 12px 16px 16px; }
  .section + .section { border-top: 1px solid var(--divider-color, #e0e0e0); }
  .section h3 { margin: 0 0 8px; font-size: 14px; font-weight: 500; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .5px; }
  .kv { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; font-size: 14px; }
  .kv .k { color: var(--secondary-text-color); }
  .mono { font-family: var(--code-font-family, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace); font-size: 13px; }
  .hint { font-size: 13px; color: var(--secondary-text-color); line-height: 1.45; }
  .hint.warn { color: var(--warning-color, #ffa600); }
  .disc { margin-top: 10px; border-top: 1px solid var(--divider-color, #e0e0e0); }
  .disc-row { display: grid; grid-template-columns: 110px 90px 1fr auto; gap: 8px; align-items: baseline; padding: 6px 0;
              border-bottom: 1px solid var(--divider-color, #e0e0e0); font-size: 14px; }
  .disc-row .c { color: var(--secondary-text-color); font-size: 13px; }
  .unknown-list { display: flex; flex-direction: column; }
  .unknown { display: flex; align-items: center; gap: 12px; padding: 6px 0; border-bottom: 1px solid var(--divider-color, #e0e0e0);
             cursor: pointer; font-size: 14px; }
  .unknown:last-child { border-bottom: 0; }
  .unknown:hover .mono { color: var(--primary-color); }
  .unknown .c { margin-left: auto; color: var(--secondary-text-color); font-size: 13px; white-space: nowrap; }
  .filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
  .filters select, .filters input[type="search"] { font: inherit; font-size: 14px; color: var(--primary-text-color);
          background: var(--card-background-color, #fff); border: 1px solid var(--divider-color, #ccc); border-radius: 8px;
          padding: 8px 10px; min-height: 38px; box-sizing: border-box; }
  .filters input[type="search"] { flex: 1; min-width: 180px; }
  .filters label { display: inline-flex; align-items: center; gap: 6px; font-size: 14px; cursor: pointer; user-select: none; }
  .btn { font: inherit; font-size: 14px; font-weight: 500; border-radius: 8px; padding: 8px 14px; min-height: 38px; cursor: pointer;
         border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .count { font-size: 13px; color: var(--secondary-text-color); margin-left: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  thead th { text-align: left; font-weight: 500; color: var(--secondary-text-color); padding: 10px 8px; position: sticky; top: 0;
             background: var(--ha-card-background, var(--card-background-color, #fff)); border-bottom: 1px solid var(--divider-color, #e0e0e0);
             white-space: nowrap; z-index: 1; }
  tbody td { padding: 7px 8px; border-bottom: 1px solid var(--divider-color, #eee); vertical-align: top; }
  tbody tr.row { cursor: pointer; }
  tbody tr.row:hover { background: rgba(var(--rgb-primary-color, 3,169,244), .06); }
  tbody tr.new { animation: flash 1.2s ease-out; }
  @keyframes flash { from { background: rgba(var(--rgb-primary-color, 3,169,244), .18); } to { background: transparent; } }
  .dir { font-weight: 600; }
  .dir.rx { color: var(--success-color, #43a047); }
  .dir.tx { color: var(--info-color, #039be5); }
  .tag { font-size: 11px; padding: 1px 6px; border-radius: 10px; background: rgba(var(--rgb-warning-color, 255,166,0), .18);
         color: var(--warning-color, #ffa600); font-weight: 500; white-space: nowrap; }
  td.mono, .nowrap { white-space: nowrap; }
  .gw { font-size: 12px; padding: 2px 8px; border-radius: 10px; background: var(--secondary-background-color, #f0f0f0);
        color: var(--secondary-text-color); }
  .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 240px; }
  .dec { color: var(--secondary-text-color); word-break: break-word; }
  .table-wrap { max-height: calc(100vh - 230px); overflow: auto; }
  tr.detail td { background: var(--secondary-background-color, #f5f5f5); padding: 12px 16px; }
  .empty { padding: 32px 16px; text-align: center; color: var(--secondary-text-color); }
  .err { padding: 24px; color: var(--error-color); }
  :host([narrow]) .hide-narrow { display: none; }
`;

class EltakoMonitorPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "gateways";
    this._overview = null;
    this._rows = [];
    this._filter = { gw: "", dir: "", text: "", unknown: false };
    this._paused = false;
    this._pausedBuffer = [];
    this._expanded = new Set();
    this._newSeqs = new Set();
    this._error = null;
    this._connected = false;
    this._built = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._menuButton) { this._menuButton.hass = hass; }
    if (first) this._start();
  }
  get hass() { return this._hass; }

  set narrow(v) {
    this._narrow = v;
    this.toggleAttribute("narrow", !!v);
    if (this._menuButton) this._menuButton.narrow = v;
  }

  set panel(p) { this._panel = p; }

  connectedCallback() {
    this._build();
    this._timer = setInterval(() => this._loadOverview(), OVERVIEW_INTERVAL);
    this._tick = setInterval(() => this._tab === "gateways" && this._renderGateways(), 1000);
    if (this._hass && !this._unsub) this._start();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearInterval(this._tick);
    if (this._unsub) { this._unsub.then((u) => u && u()).catch(() => {}); this._unsub = null; }
    this._connected = false;
  }

  // ---------------------------------------------------------------- data

  async _start() {
    if (!this._hass || this._unsub || !this.isConnected) return;
    try {
      await this._loadOverview();
      const rows = await this._hass.callWS({ type: "eltako/monitor/telegrams", limit: MAX_ROWS });
      this._rows = rows.reverse();
      this._unsub = this._hass.connection.subscribeMessage(
        (ev) => this._onTelegrams(ev.telegrams || []),
        { type: "eltako/monitor/subscribe" }
      );
      await this._unsub;
      this._connected = true;
      this._error = null;
    } catch (e) {
      this._error = e && e.message ? e.message : String(e);
      this._unsub = null;
    }
    this._render();
  }

  async _loadOverview() {
    if (!this._hass) return;
    try {
      this._overview = await this._hass.callWS({ type: "eltako/monitor/overview" });
      this._error = null;
    } catch (e) {
      this._error = e && e.message ? e.message : String(e);
    }
    if (this._tab === "gateways") this._renderGateways();
    this._renderHeader();
  }

  _onTelegrams(rows) {
    if (this._paused) {
      this._pausedBuffer.push(...rows);
      this._renderHeader();
      return;
    }
    this._add(rows);
  }

  _add(rows) {
    for (const r of rows) this._newSeqs.add(r.seq);
    this._rows = rows.slice().reverse().concat(this._rows).slice(0, MAX_ROWS);
    if (this._tab === "telegrams") this._renderTable();
    setTimeout(() => { for (const r of rows) this._newSeqs.delete(r.seq); }, 1300);
  }

  // ---------------------------------------------------------------- render

  _build() {
    if (this._built) return;
    this._built = true;
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div class="toolbar">
        <span id="menu"></span>
        <div class="title">Eltako</div>
        <div class="live" id="live"></div>
      </div>
      <div class="tabs" role="tablist">
        <button class="tab" role="tab" data-tab="gateways">Gateways</button>
        <button class="tab" role="tab" data-tab="telegrams">Telegramme</button>
      </div>
      <div class="content" id="content"></div>`;
    const menu = document.createElement("ha-menu-button");
    menu.hass = this._hass;
    menu.narrow = this._narrow;
    this.shadowRoot.getElementById("menu").appendChild(menu);
    this._menuButton = menu;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._render(); }));
    this._render();
  }

  _render() {
    if (!this._built) return;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.setAttribute("aria-selected", String(b.dataset.tab === this._tab)));
    this._renderHeader();
    if (this._tab === "gateways") this._renderGateways();
    else this._renderTelegrams();
  }

  _renderHeader() {
    const live = this.shadowRoot && this.shadowRoot.getElementById("live");
    if (!live) return;
    if (this._error) { live.innerHTML = `<span class="dot off"></span>Fehler`; return; }
    if (this._paused) { live.innerHTML = `<span class="dot paused"></span>Pausiert · ${fmt(this._pausedBuffer.length)} neu`; return; }
    live.innerHTML = this._connected ? `<span class="dot"></span>Live` : `<span class="dot off"></span>Verbinde …`;
  }

  _renderGateways() {
    const c = this.shadowRoot && this.shadowRoot.getElementById("content");
    if (!c || this._tab !== "gateways") return;
    if (this._error && !this._overview) {
      c.innerHTML = `<div class="card err">Der Telegramm-Monitor antwortet nicht: ${esc(this._error)}</div>`;
      return;
    }
    const o = this._overview;
    if (!o) { c.innerHTML = `<div class="empty">Lade …</div>`; return; }
    if (!o.gateways.length) { c.innerHTML = `<div class="card empty">Kein Gateway eingerichtet.</div>`; return; }
    const now = Date.now() / 1000;
    const uptime = now - o.started;
    c.innerHTML = `<div class="grid">${o.gateways.map((g) => this._gatewayCard(g, now, uptime)).join("")}</div>`;
    c.querySelectorAll(".unknown").forEach((el) =>
      el.addEventListener("click", () => {
        this._filter = { gw: el.dataset.gw, dir: "rx", text: el.dataset.addr, unknown: false };
        this._tab = "telegrams";
        this._render();
      }));
  }

  _gatewayCard(g, now, uptime) {
    const isBus = g.protocol === "ESP2";
    const status = g.connected
      ? `<span class="chip"><span class="dot"></span>Verbunden</span>`
      : `<span class="chip off"><span class="dot off"></span>Getrennt</span>`;
    const metric = (v, l) => `<div class="metric"><div class="v">${v}</div><div class="l">${l}</div></div>`;

    let bus = "";
    if (isBus) {
      let body;
      if (g.polls_total > 0) {
        const n = g.polled_positions.length;
        body = `
          <div class="kv">
            <span class="k">Polls pro Minute</span><span>${fmt(g.polls_per_minute)}</span>
            <span class="k">Polls gesamt</span><span>${fmt(g.polls_total)}</span>
            <span class="k">Letzter Poll</span><span>${ago(g.last_poll, now)}</span>
            <span class="k">Abgefragte Positionen</span><span>${n} <span class="mono">(${esc(positionsText(g.polled_positions))})</span></span>
          </div>
          ${g.discovery.length ? `
            <div class="disc">${g.discovery.map((d) => `
              <div class="disc-row"><span class="mono">Pos. ${esc(d.position)}${d.size > 1 ? `–${esc(d.position + d.size - 1)}` : ""}</span>
                <span>${d.is_fam ? "FAM14" : `${esc(d.size)} ${d.size === 1 ? "Kanal" : "Kanäle"}`}</span>
                <span class="mono sub">Modell ${esc(d.model || "–")}</span>
                <span class="c">${ago(d.seen, now)}</span></div>`).join("")}
            </div>` : ""}
          <p class="hint">Der FAM14 fragt diese Bus-Positionen reihum ab. Daraus entsteht später der passive Busscan.</p>`;
      } else if (uptime > 60) {
        body = `<p class="hint warn">Seit dem Start des Monitors (${ago(now - uptime, now)}) kein Poll-Telegramm empfangen.
          Ohne FAM14-Polls kann der passive Busscan an diesem Gateway nichts erkennen.</p>`;
      } else {
        body = `<p class="hint">Warte auf Poll-Telegramme des FAM14 …</p>`;
      }
      bus = `<div class="section"><h3>FAM14-Bus</h3>${body}</div>`;
    }

    const unknown = g.unknown_addresses.slice(0, 8);
    const unknownHtml = unknown.length
      ? `<div class="section"><h3>Unbekannte Absender (${g.unknown_addresses.length})</h3>
           <div class="unknown-list">${unknown.map((u) => `
             <div class="unknown" data-gw="${g.id}" data-addr="${esc(u.address)}" title="Telegramme dieser Adresse anzeigen">
               <span class="mono">${esc(u.address)}</span>
               <span class="c">${fmt(u.count)}× · ${ago(u.last, now)}</span>
             </div>`).join("")}</div>
           <p class="hint">Adressen, die Telegramme schicken, aber in der Konfiguration dieses Gateways fehlen.</p></div>`
      : "";

    return `
      <div class="card">
        <div class="card-head">
          <div class="names">
            <h2 title="${esc(g.full_name)}">${esc(g.name)}</h2>
            <div class="sub">${esc(g.type_label)} · Base-ID <span class="mono">${esc(g.base_id)}</span></div>
            <div class="sub mono">${esc(g.serial_path)}</div>
          </div>
          ${status}
        </div>
        <div class="metrics">
          ${metric(fmt(g.rx_per_minute), "Empfangen / min")}
          ${metric(fmt(g.tx_per_minute), "Gesendet / min")}
          ${metric(fmt(g.devices), "Konfigurierte Geräte")}
          ${metric(fmt(g.rx_total), "Empfangen gesamt")}
          ${metric(fmt(g.tx_total), "Gesendet gesamt")}
          ${metric(ago(g.last_rx, now), "Letzter Empfang")}
        </div>
        ${bus}
        ${unknownHtml}
      </div>`;
  }

  _renderTelegrams() {
    const c = this.shadowRoot.getElementById("content");
    const gws = (this._overview && this._overview.gateways) || [];
    const f = this._filter;
    c.innerHTML = `
      <div class="filters">
        <select id="f-gw" aria-label="Gateway">
          <option value="">Alle Gateways</option>
          ${gws.map((g) => `<option value="${g.id}" ${String(f.gw) === String(g.id) ? "selected" : ""}>${esc(g.name)}</option>`).join("")}
        </select>
        <select id="f-dir" aria-label="Richtung">
          <option value="">Beide Richtungen</option>
          <option value="rx" ${f.dir === "rx" ? "selected" : ""}>Empfangen</option>
          <option value="tx" ${f.dir === "tx" ? "selected" : ""}>Gesendet</option>
        </select>
        <input type="search" id="f-text" placeholder="Adresse, Name, Typ …" value="${esc(f.text)}">
        <label><input type="checkbox" id="f-unknown" ${f.unknown ? "checked" : ""}> nur unbekannte</label>
        <button class="btn ${this._paused ? "primary" : ""}" id="pause">${this._paused ? "Fortsetzen" : "Pausieren"}</button>
        <button class="btn" id="clear">Leeren</button>
      </div>
      <div class="card"><div class="table-wrap" id="table"></div></div>`;
    const upd = () => {
      this._filter = {
        gw: c.querySelector("#f-gw").value,
        dir: c.querySelector("#f-dir").value,
        text: c.querySelector("#f-text").value,
        unknown: c.querySelector("#f-unknown").checked,
      };
      this._renderTable();
    };
    ["#f-gw", "#f-dir", "#f-unknown"].forEach((s) => c.querySelector(s).addEventListener("change", upd));
    c.querySelector("#f-text").addEventListener("input", upd);
    c.querySelector("#pause").addEventListener("click", () => {
      this._paused = !this._paused;
      if (!this._paused && this._pausedBuffer.length) { const b = this._pausedBuffer; this._pausedBuffer = []; this._add(b); }
      this._renderTelegrams();
      this._renderHeader();
    });
    c.querySelector("#clear").addEventListener("click", async () => {
      try { await this._hass.callWS({ type: "eltako/monitor/clear" }); } catch (e) { /* ignore */ }
      this._rows = []; this._pausedBuffer = []; this._expanded.clear();
      this._renderTable(); this._loadOverview();
    });
    this._renderTable();
  }

  _filtered() {
    const f = this._filter;
    const t = f.text.trim().toLowerCase();
    return this._rows.filter((r) =>
      (!f.gw || String(r.gw) === String(f.gw)) &&
      (!f.dir || r.dir === f.dir) &&
      (!f.unknown || (r.dir === "rx" && r.address && !r.name)) &&
      (!t || [r.address, r.name, r.type, r.gw_name, r.data, r.eep].some((v) => v && String(v).toLowerCase().includes(t))));
  }

  _renderTable() {
    const wrap = this.shadowRoot.getElementById("table");
    if (!wrap) return;
    const rows = this._filtered();
    const shown = rows.slice(0, RENDER_ROWS);
    const multiGw = ((this._overview && this._overview.gateways.length) || 0) > 1;
    if (!shown.length) {
      wrap.innerHTML = `<div class="empty">${this._rows.length ? "Keine Telegramme für diesen Filter." : "Noch keine Telegramme empfangen."}</div>`;
      return;
    }
    const body = shown.map((r) => {
      const open = this._expanded.has(r.seq);
      const name = r.name
        ? `<span class="name" title="${esc(r.name)}">${esc(r.name)}${r.role === "sender" ? " <span class=\"sub\">(Sender)</span>" : ""}</span>`
        : (r.address && r.dir === "rx" ? `<span class="tag">unbekannt</span>`
          : (!r.address ? `<span class="sub">${esc(BUS_TYPES[r.type] || r.type)}</span>` : ""));
      const main = `
        <tr class="row ${this._newSeqs.has(r.seq) ? "new" : ""}" data-seq="${r.seq}">
          <td class="mono">${clock(r.ts)}</td>
          ${multiGw ? `<td class="hide-narrow nowrap"><span class="gw">${esc(r.gw_name)}</span></td>` : ""}
          <td class="dir ${r.dir}" title="${r.dir === "rx" ? "empfangen" : "gesendet"}">${r.dir === "rx" ? "↓" : "↑"}</td>
          <td class="mono">${r.address ? esc(r.address) : (r.position !== null && r.position !== undefined ? `Pos. ${esc(r.position)}` : "–")}</td>
          <td>${name}</td>
          <td class="hide-narrow">${esc(r.type)}</td>
          <td class="mono hide-narrow">${esc(r.data || "")}</td>
          <td class="dec hide-narrow">${esc(decodedText(r.decoded))}</td>
        </tr>`;
      if (!open) return main;
      const cols = 7 + (multiGw ? 1 : 0);
      return main + `
        <tr class="detail"><td colspan="${cols}">
          <div class="kv">
            <span class="k">Gateway</span><span>${esc(r.gw_name)}</span>
            <span class="k">Typ</span><span>${esc(r.type)} · ORG ${esc(r.org || "–")} · Status ${esc(r.status || "–")}</span>
            ${r.eep ? `<span class="k">EEP</span><span>${esc(r.eep)}${r.platform ? ` · ${esc(r.platform)}` : ""}</span>` : ""}
            <span class="k">Rohdaten</span><span class="mono">${esc(r.raw || "–")}</span>
            ${r.decoded ? `<span class="k">Dekodiert</span><span>${Object.entries(r.decoded).map(([k, v]) => `${esc(k)} = <b>${esc(v)}</b>`).join("<br>")}</span>` : ""}
          </div>
        </td></tr>`;
    }).join("");
    wrap.innerHTML = `
      <table>
        <thead><tr>
          <th>Zeit</th>${multiGw ? `<th class="hide-narrow">Gateway</th>` : ""}<th></th><th>Adresse</th><th>Gerät</th>
          <th class="hide-narrow">Typ</th><th class="hide-narrow">Daten</th><th class="hide-narrow">Dekodiert</th>
        </tr></thead>
        <tbody>${body}</tbody>
      </table>
      ${rows.length > RENDER_ROWS ? `<div class="empty">${fmt(rows.length - RENDER_ROWS)} ältere Telegramme ausgeblendet</div>` : ""}`;
    wrap.querySelectorAll("tr.row").forEach((tr) =>
      tr.addEventListener("click", () => {
        const s = Number(tr.dataset.seq);
        this._expanded.has(s) ? this._expanded.delete(s) : this._expanded.add(s);
        this._renderTable();
      }));
  }
}

customElements.define("eltako-monitor-panel", EltakoMonitorPanel);
