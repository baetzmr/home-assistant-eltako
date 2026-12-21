// Eltako telegram monitor - admin panel of the Eltako integration.
// Plain web component, no build step. Talks to the integration via the
// websocket commands in monitor.py (eltako/monitor/*).

const MAX_ROWS = 1000;          // telegrams kept in the browser
const RENDER_ROWS = 300;        // rows rendered in the table
const OVERVIEW_INTERVAL = 2000; // ms
const DETAIL_INTERVAL = 3000;   // ms, reception / bus tab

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
const hex2 = (n) => Number(n).toString(16).toUpperCase().padStart(2, "0");

function decodedText(dec) {
  if (!dec) return "";
  return Object.entries(dec).map(([k, v]) => `${k}=${v}`).join(" · ");
}

function sigClass(dbm) {
  if (dbm === null || dbm === undefined) return "";
  if (dbm >= -70) return "sig-good";
  if (dbm >= -85) return "sig-ok";
  return "sig-weak";
}

const dbmText = (dbm) => `${String(dbm).replace("-", "−")} dBm`;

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
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--success-color, #43a047); display: inline-block; flex: none; }
  .dot.off { background: var(--error-color, #db4437); }
  .dot.paused { background: var(--warning-color, #ffa600); }
  .tabs { display: flex; gap: 0; background: var(--app-header-background-color, var(--primary-color)); padding: 0 8px; overflow-x: auto; }
  .tab { appearance: none; border: 0; background: none; color: var(--app-header-text-color, #fff); opacity: .7; cursor: pointer;
         font: inherit; font-size: 14px; font-weight: 500; letter-spacing: .4px; padding: 12px 16px; border-bottom: 2px solid transparent;
         text-transform: uppercase; white-space: nowrap; }
  .tab[aria-selected="true"] { opacity: 1; border-bottom-color: var(--app-header-text-color, #fff); }
  .content { padding: 16px; max-width: 1400px; margin: 0 auto; box-sizing: border-box; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 16px; }
  :host([narrow]) .grid { grid-template-columns: 1fr; }
  :host([narrow]) .content { padding: 8px; }
  .card { background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: var(--ha-card-border-radius, 12px);
          border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0)); box-shadow: var(--ha-card-box-shadow, none);
          overflow: hidden; }
  .card + .card { margin-top: 16px; }
  .grid > .card { margin: 0; }
  .link { cursor: pointer; color: var(--primary-color); margin-left: 8px; white-space: nowrap; }
  .link:hover { text-decoration: underline; }
  .sub .mono { white-space: nowrap; }
  .card-head { display: flex; align-items: flex-start; gap: 12px; padding: 16px 16px 8px; }
  .card-head .names { flex: 1; min-width: 0; }
  .card-head h2 { margin: 0; font-size: 18px; font-weight: 500; line-height: 1.3; }
  .sub { color: var(--secondary-text-color); font-size: 13px; margin-top: 2px; word-break: break-all; }
  .chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 500; padding: 4px 10px; border-radius: 16px;
          white-space: nowrap; background: rgba(var(--rgb-success-color, 67,160,71), .15); color: var(--success-color, #43a047); }
  .chip.off { background: rgba(var(--rgb-error-color, 219,68,55), .15); color: var(--error-color, #db4437); }
  .chip.neutral { background: var(--secondary-background-color, #f0f0f0); color: var(--secondary-text-color); }
  .chip.warn { background: rgba(var(--rgb-warning-color, 255,166,0), .15); color: var(--warning-color, #ffa600); }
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
  .hint { font-size: 13px; color: var(--secondary-text-color); line-height: 1.45; margin: 8px 0 0; }
  .hint.warn { color: var(--warning-color, #ffa600); }
  .intro { font-size: 14px; color: var(--secondary-text-color); line-height: 1.5; margin: 0 0 16px; max-width: 900px; }
  .unknown-list { display: flex; flex-direction: column; }
  .unknown { display: flex; align-items: center; gap: 12px; padding: 6px 0; border-bottom: 1px solid var(--divider-color, #e0e0e0);
             cursor: pointer; font-size: 14px; }
  .unknown:last-child { border-bottom: 0; }
  .unknown:hover .mono { color: var(--primary-color); }
  .unknown .c { margin-left: auto; color: var(--secondary-text-color); font-size: 13px; white-space: nowrap; }
  .disc { margin-top: 10px; border-top: 1px solid var(--divider-color, #e0e0e0); }
  .disc-row { display: grid; grid-template-columns: 110px 90px 1fr auto; gap: 8px; align-items: baseline; padding: 6px 0;
              border-bottom: 1px solid var(--divider-color, #e0e0e0); font-size: 14px; }
  .disc-row .c { color: var(--secondary-text-color); font-size: 13px; }
  .filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
  .filters select, .filters input[type="search"] { font: inherit; font-size: 14px; color: var(--primary-text-color);
          background: var(--card-background-color, #fff); border: 1px solid var(--divider-color, #ccc); border-radius: 8px;
          padding: 8px 10px; min-height: 38px; box-sizing: border-box; }
  .filters input[type="search"] { flex: 1; min-width: 180px; }
  .filters label { display: inline-flex; align-items: center; gap: 6px; font-size: 14px; cursor: pointer; user-select: none; white-space: nowrap; }
  .btn { font: inherit; font-size: 14px; font-weight: 500; border-radius: 8px; padding: 8px 14px; min-height: 38px; cursor: pointer;
         border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  thead th { text-align: left; font-weight: 500; color: var(--secondary-text-color); padding: 10px 8px; position: sticky; top: 0;
             background: var(--ha-card-background, var(--card-background-color, #fff)); border-bottom: 1px solid var(--divider-color, #e0e0e0);
             white-space: nowrap; z-index: 1; }
  thead th.num, td.num { text-align: right; }
  tbody td { padding: 7px 8px; border-bottom: 1px solid var(--divider-color, #eee); vertical-align: top; }
  tbody tr.row { cursor: pointer; }
  tbody tr.row:hover { background: rgba(var(--rgb-primary-color, 3,169,244), .06); }
  tbody tr.new { animation: flash 1.2s ease-out; }
  @keyframes flash { from { background: rgba(var(--rgb-primary-color, 3,169,244), .18); } to { background: transparent; } }
  td.mono, .nowrap { white-space: nowrap; }
  .gws { display: flex; flex-wrap: wrap; gap: 4px; }
  .gw { font-size: 12px; padding: 2px 8px; border-radius: 10px; background: var(--secondary-background-color, #f0f0f0);
        color: var(--secondary-text-color); white-space: nowrap; }
  .gw .ms { opacity: .75; }
  .dir { font-weight: 600; }
  .dir.rx { color: var(--success-color, #43a047); }
  .dir.tx { color: var(--info-color, #039be5); }
  .tag { font-size: 11px; padding: 1px 6px; border-radius: 10px; background: rgba(var(--rgb-warning-color, 255,166,0), .18);
         color: var(--warning-color, #ffa600); font-weight: 500; white-space: nowrap; }
  .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 260px; display: block; }
  .via { display: block; font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; }
  .dec { color: var(--secondary-text-color); word-break: break-word; }
  .table-wrap { max-height: calc(100vh - 230px); overflow: auto; }
  tr.detail td { background: var(--secondary-background-color, #f5f5f5); padding: 12px 16px; }
  .empty { padding: 32px 16px; text-align: center; color: var(--secondary-text-color); }
  .err { padding: 24px; color: var(--error-color); }
  :host([narrow]) .hide-narrow { display: none; }
  /* reception */
  .pct { display: flex; align-items: center; gap: 8px; justify-content: flex-end; white-space: nowrap; }
  .bar { width: 64px; height: 6px; border-radius: 3px; background: var(--divider-color, #e0e0e0); overflow: hidden; flex: none; }
  .bar > span { display: block; height: 100%; background: var(--success-color, #43a047); border-radius: 3px; }
  .bar.warn > span { background: var(--warning-color, #ffa600); }
  .pct .n { font-variant-numeric: tabular-nums; min-width: 42px; text-align: right; }
  .pct.none { color: var(--disabled-text-color, #bdbdbd); }
  .delay { font-size: 12px; color: var(--secondary-text-color); text-align: right; white-space: nowrap; }
  .summary { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
  .rline { font-size: 12px; color: var(--secondary-text-color); text-align: right; white-space: nowrap; margin-top: 2px; }
  .rep { color: var(--warning-color, #ffa600); }
  .sig-good { color: var(--success-color, #43a047); }
  .sig-ok { color: var(--secondary-text-color); }
  .sig-weak { color: var(--error-color, #db4437); }
  .badge { font-size: 11px; padding: 1px 6px; border-radius: 10px; white-space: nowrap; font-weight: 500;
           background: var(--secondary-background-color, #f0f0f0); color: var(--secondary-text-color); }
  .badge.need { background: rgba(var(--rgb-warning-color, 255,166,0), .18); color: var(--warning-color, #ffa600); }
  .badge.ok { background: rgba(var(--rgb-success-color, 67,160,71), .15); color: var(--success-color, #43a047); }
  .gw.rep { background: rgba(var(--rgb-warning-color, 255,166,0), .15); color: var(--warning-color, #ffa600); }
  .gw.send { background: rgba(var(--rgb-info-color, 3,155,229), .15); color: var(--info-color, #039be5); }
  /* bus */
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; padding: 16px; }
  :host([narrow]) .tiles { padding: 8px; }
  :host([narrow]) .tile .pos .mono { display: none; }
  :host([narrow]) .bar { display: none; }
  :host([narrow]) .pct .n { min-width: 0; }
  :host([narrow]) .name { max-width: 150px; }
  :host([narrow]) .card-head { flex-wrap: wrap; }
  :host([narrow]) .cfg { display: none; }
  :host([narrow]) td, :host([narrow]) th { padding-left: 6px; padding-right: 6px; }
  .tile { border-radius: 10px; padding: 10px 12px; border: 1px solid var(--divider-color, #e0e0e0); min-height: 74px;
          background: var(--ha-card-background, var(--card-background-color, #fff)); position: relative; overflow: hidden; }
  .tile::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px; background: var(--divider-color, #e0e0e0); }
  .tile.ok::before { background: var(--success-color, #43a047); }
  .tile.extra::before { background: var(--warning-color, #ffa600); }
  .tile.quiet { border-style: dashed; }
  .tile .pos { display: flex; justify-content: space-between; align-items: baseline; font-size: 12px; color: var(--secondary-text-color); }
  .tile .pos b { font-size: 16px; color: var(--primary-text-color); font-weight: 500; }
  .tile .tn { font-size: 13px; margin-top: 4px; line-height: 1.3; overflow: hidden; text-overflow: ellipsis; display: -webkit-box;
              -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
  .tile .ts { font-size: 12px; color: var(--secondary-text-color); margin-top: 4px; }
  .tile.extra .tn { color: var(--warning-color, #ffa600); }
  .legend { display: flex; flex-wrap: wrap; gap: 16px; font-size: 13px; color: var(--secondary-text-color); padding: 0 16px 16px; }
  .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px;
                         vertical-align: -1px; background: var(--divider-color, #e0e0e0); }
  .legend .l-ok::before { background: var(--success-color, #43a047); }
  .legend .l-extra::before { background: var(--warning-color, #ffa600); }
`;

class EltakoMonitorPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "gateways";
    this._overview = null;
    this._reception = null;
    this._bus = null;
    this._rows = [];
    this._filter = { gw: "", dir: "", text: "", unknown: false, merge: true };
    this._recFilter = { text: "", kind: "" };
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
    this._detailTimer = setInterval(() => this._loadDetail(), DETAIL_INTERVAL);
    this._tick = setInterval(() => this._tab === "gateways" && this._renderGateways(), 1000);
    if (this._hass && !this._unsub) this._start();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearInterval(this._detailTimer);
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

  async _loadDetail() {
    if (!this._hass) return;
    try {
      if (this._tab === "reception") {
        this._reception = await this._hass.callWS({ type: "eltako/monitor/reception" });
        this._renderReceptionTable();
      } else if (this._tab === "bus") {
        this._bus = await this._hass.callWS({ type: "eltako/monitor/bus" });
        this._renderBus();
      }
    } catch (e) { /* shown by the overview */ }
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
        <button class="tab" role="tab" data-tab="reception">Empfang</button>
        <button class="tab" role="tab" data-tab="bus">Bus</button>
      </div>
      <div class="content" id="content"></div>`;
    const menu = document.createElement("ha-menu-button");
    menu.hass = this._hass;
    menu.narrow = this._narrow;
    this.shadowRoot.getElementById("menu").appendChild(menu);
    this._menuButton = menu;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._render(); this._loadDetail(); }));
    this._render();
  }

  _render() {
    if (!this._built) return;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.setAttribute("aria-selected", String(b.dataset.tab === this._tab)));
    this._renderHeader();
    if (this._tab === "gateways") this._renderGateways();
    else if (this._tab === "telegrams") this._renderTelegrams();
    else if (this._tab === "reception") this._renderReception();
    else this._renderBus();
  }

  _renderHeader() {
    const live = this.shadowRoot && this.shadowRoot.getElementById("live");
    if (!live) return;
    if (this._error) { live.innerHTML = `<span class="dot off"></span>Fehler`; return; }
    if (this._paused) { live.innerHTML = `<span class="dot paused"></span>Pausiert · ${fmt(this._pausedBuffer.length)} neu`; return; }
    live.innerHTML = this._connected ? `<span class="dot"></span>Live` : `<span class="dot off"></span>Verbinde …`;
  }

  _content(tab) {
    const c = this.shadowRoot && this.shadowRoot.getElementById("content");
    return c && this._tab === tab ? c : null;
  }

  // ------------------------------------------------------------ gateways

  _renderGateways() {
    const c = this._content("gateways");
    if (!c) return;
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
        this._filter = { ...this._filter, gw: el.dataset.gw, dir: "rx", text: el.dataset.addr, unknown: false };
        this._tab = "telegrams";
        this._render();
      }));
    c.querySelectorAll("[data-goto]").forEach((el) =>
      el.addEventListener("click", () => { this._tab = el.dataset.goto; this._render(); this._loadDetail(); }));
  }

  _gatewayCard(g, now, uptime) {
    const isBus = g.protocol === "ESP2";
    const status = g.connected
      ? `<span class="chip"><span class="dot"></span>Verbunden</span>`
      : `<span class="chip off"><span class="dot off"></span>Getrennt</span>`;
    const metric = (v, l) => `<div class="metric"><div class="v">${v}</div><div class="l">${l}</div></div>`;

    let bus = "";
    if (isBus) {
      const rows = [];
      rows.push(`<span class="k">Aktoren gemeldet</span><span>${fmt(g.bus_seen)}<a class="link" data-goto="bus">Bus-Übersicht ›</a></span>`);
      if (g.fam14_base_id) rows.push(`<span class="k">FAM14-Funk-ID</span><span><span class="mono">${esc(g.fam14_base_id)}</span> <span class="sub" style="display:inline">(${g.fam14_stored ? "gespeichert" : "erkannt"} über ${esc(g.fam14_radio_gw)})</span></span>`);
      if (g.polls_total > 0) {
        rows.push(`<span class="k">Polls pro Minute</span><span>${fmt(g.polls_per_minute)}</span>`);
        rows.push(`<span class="k">Abgefragte Positionen</span><span>${g.polled_positions.length} <span class="mono">(${esc(positionsText(g.polled_positions))})</span></span>`);
      }
      let hint = "";
      if (g.polls_total === 0 && uptime > 60) {
        hint = `<p class="hint">Dieses Gateway reicht keine FAM14-Abfragen weiter. Die Bus-Übersicht nutzt deshalb die Statusmeldungen der Aktoren.</p>`;
      }
      if (!g.fam14_base_id && uptime > 60) {
        hint += `<p class="hint">Die FAM14-Funk-ID wird erkannt, sobald ein Aktor schaltet und seine Meldung auch per Funk ankommt.</p>`;
      }
      const disc = g.discovery.length ? `
        <div class="disc">${g.discovery.map((d) => `
          <div class="disc-row"><span class="mono">Pos. ${esc(d.position)}${d.size > 1 ? `–${esc(d.position + d.size - 1)}` : ""}</span>
            <span>${d.is_fam ? "FAM14" : `${esc(d.size)} ${d.size === 1 ? "Kanal" : "Kanäle"}`}</span>
            <span class="mono sub">Modell ${esc(d.model || "–")}</span>
            <span class="c">${ago(d.seen, now)}</span></div>`).join("")}
        </div>` : "";
      bus = `<div class="section"><h3>FAM14-Bus</h3><div class="kv">${rows.join("")}</div>${disc}${hint}</div>`;
    }

    const unknown = g.unknown_addresses.slice(0, 8);
    const unknownHtml = unknown.length
      ? `<div class="section"><h3>Unbekannte Absender (${g.unknown_addresses.length})</h3>
           <div class="unknown-list">${unknown.map((u) => `
             <div class="unknown" data-gw="${g.id}" data-addr="${esc(u.address)}" title="Telegramme dieser Adresse anzeigen">
               <span class="mono">${esc(u.address)}</span>
               <span class="c">${fmt(u.count)}× · ${ago(u.last, now)}</span>
             </div>`).join("")}</div>
           <p class="hint">Adressen, die Telegramme schicken, aber an keinem Gateway konfiguriert sind.</p></div>`
      : `<div class="section"><h3>Unbekannte Absender</h3><p class="hint" style="margin:0">Keine – alle Absender sind an einem Gateway konfiguriert.</p></div>`;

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

  // ----------------------------------------------------------- telegrams

  _renderTelegrams() {
    const c = this._content("telegrams");
    if (!c) return;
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
        <label title="Dasselbe Telegramm an mehreren Gateways als eine Zeile"><input type="checkbox" id="f-merge" ${f.merge ? "checked" : ""}> Doppelte zusammenfassen</label>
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
        merge: c.querySelector("#f-merge").checked,
      };
      this._renderTable();
    };
    ["#f-gw", "#f-dir", "#f-unknown", "#f-merge"].forEach((s) => c.querySelector(s).addEventListener("change", upd));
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

  _events() {
    // Rows of the same event (same telegram on several gateways) grouped.
    const f = this._filter;
    const groups = [];
    const bySeq = new Map();
    const ordered = this._rows.slice().reverse();   // oldest first: parents before children
    for (const r of ordered) {
      const ref = r.dup_of || r.copy_of;
      const parent = f.merge && ref ? bySeq.get(ref) : null;
      if (parent) { parent.members.push(r); continue; }
      const g = { head: r, members: [r] };
      bySeq.set(r.seq, g);
      groups.push(g);
    }
    return groups.reverse();
  }

  _filtered() {
    const f = this._filter;
    const t = f.text.trim().toLowerCase();
    const match = (r) =>
      (!f.gw || String(r.gw) === String(f.gw)) &&
      (!f.dir || r.dir === f.dir) &&
      (!f.unknown || (r.dir === "rx" && r.address && !r.known)) &&
      (!t || [r.address, r.name, r.type, r.gw_name, r.data, r.eep, r.bus_address].some((v) => v && String(v).toLowerCase().includes(t)));
    return this._events().filter((g) => g.members.some(match));
  }

  _nameCell(r) {
    let name = "";
    if (r.name) {
      name = `<span class="name" title="${esc(r.name)}">${esc(r.name)}${r.role === "sender" ? ` <span class="sub" style="display:inline">(Sender)</span>` : ""}</span>`;
    } else if (r.via === "fam14" && r.bus_address) {
      name = `<span class="name">Bus-Position ${esc(r.bus_address.slice(-2))}</span>`;
    } else if (r.address && r.dir === "rx") {
      name = `<span class="tag">unbekannt</span>`;
    } else if (!r.address) {
      name = `<span class="sub">${esc(BUS_TYPES[r.type] || r.type)}</span>`;
    }
    if (r.echo) name += `<span class="via">eigenes Telegramm, zurückgehört</span>`;
    else if (r.via === "fam14") name += `<span class="via">über FAM14-Funk · Bus <span class="mono">${esc(r.bus_address)}</span></span>`;
    else if (r.via === "other" && r.configured_gw_name) name += `<span class="via">konfiguriert an ${esc(r.configured_gw_name)}</span>`;
    return name;
  }

  _gwChips(group) {
    return `<div class="gws">${group.members.map((m, i) => {
      const rep = m.repeat > 0;
      const cls = m.dir === "tx" ? "send" : (rep ? "rep" : "");
      const label = m.dir === "tx" ? `${m.gw_name} ↑` : m.gw_name;
      const extra = [
        rep ? "Repeater" : "",
        i && m.delay_ms !== null ? `+${m.delay_ms} ms` : "",
      ].filter(Boolean).join(" · ");
      const title = [m.address, m.dbm !== null && m.dbm !== undefined ? dbmText(m.dbm) : "", rep ? `${m.repeat}× wiederholt` : ""].filter(Boolean).join(" · ");
      return `<span class="gw ${cls}" title="${esc(title)}">${esc(label)}${extra ? ` <span class="ms">${esc(extra)}</span>` : ""}</span>`;
    }).join("")}</div>`;
  }

  _renderTable() {
    const wrap = this.shadowRoot.getElementById("table");
    if (!wrap) return;
    const groups = this._filtered();
    const shown = groups.slice(0, RENDER_ROWS);
    const multiGw = ((this._overview && this._overview.gateways.length) || 0) > 1;
    if (!shown.length) {
      wrap.innerHTML = `<div class="empty">${this._rows.length ? "Keine Telegramme für diesen Filter." : "Noch keine Telegramme empfangen."}</div>`;
      return;
    }
    const cols = 7 + (multiGw ? 1 : 0);
    const body = shown.map((g) => {
      // the configured member gives the best name; the first received is the head
      const r = g.head;
      const best = g.members.find((m) => m.name && !m.via) || g.members.find((m) => m.name) || r;
      const open = this._expanded.has(r.seq);
      const isNew = g.members.some((m) => this._newSeqs.has(m.seq));
      const main = `
        <tr class="row ${isNew ? "new" : ""}" data-seq="${r.seq}">
          <td class="mono">${clock(r.ts)}</td>
          ${multiGw ? `<td class="hide-narrow">${this._gwChips(g)}</td>` : ""}
          <td class="dir ${r.dir}" title="${r.dir === "rx" ? "empfangen" : "gesendet"}">${r.dir === "rx" ? "↓" : "↑"}</td>
          <td class="mono">${best.address ? esc(best.address) : (r.position !== null && r.position !== undefined ? `Pos. ${esc(r.position)}` : "–")}</td>
          <td>${this._nameCell(best)}</td>
          <td class="hide-narrow">${esc(r.type)}</td>
          <td class="mono hide-narrow">${esc(r.data || "")}</td>
          <td class="dec hide-narrow">${esc(decodedText(best.decoded))}</td>
        </tr>`;
      if (!open) return main;
      const members = g.members.map((m) => `
        <span class="k">${esc(m.gw_name)}</span>
        <span>${m.dir === "tx" ? "gesendet " : ""}${clock(m.ts)}${m.delay_ms !== null ? ` (+${esc(m.delay_ms)} ms)` : ""} · <span class="mono">${esc(m.address || "–")}</span> · ${esc(m.type)} · Status ${esc(m.status || "–")}${m.repeat !== null && m.repeat !== undefined ? ` · ${m.repeat ? `${esc(m.repeat)}× über Repeater` : "direkt"}` : ""}${m.dbm !== null && m.dbm !== undefined ? ` · <span class="${sigClass(m.dbm)}">${esc(dbmText(m.dbm))}</span>` : ""}<br>
              <span class="mono sub">${esc(m.raw || "–")}</span></span>`).join("");
      return main + `
        <tr class="detail"><td colspan="${cols}">
          <div class="kv">
            ${best.eep ? `<span class="k">EEP</span><span>${esc(best.eep)}${best.platform ? ` · ${esc(best.platform)}` : ""}${best.configured_gw_name ? ` · konfiguriert an ${esc(best.configured_gw_name)}` : ""}</span>` : ""}
            ${members}
            ${best.decoded ? `<span class="k">Dekodiert</span><span>${Object.entries(best.decoded).map(([k, v]) => `${esc(k)} = <b>${esc(v)}</b>`).join("<br>")}</span>` : ""}
          </div>
        </td></tr>`;
    }).join("");
    wrap.innerHTML = `
      <table>
        <thead><tr>
          <th>Zeit</th>${multiGw ? `<th class="hide-narrow">Empfangen über</th>` : ""}<th></th><th>Adresse</th><th>Gerät</th>
          <th class="hide-narrow">Typ</th><th class="hide-narrow">Daten</th><th class="hide-narrow">Dekodiert</th>
        </tr></thead>
        <tbody>${body}</tbody>
      </table>
      ${groups.length > RENDER_ROWS ? `<div class="empty">${fmt(groups.length - RENDER_ROWS)} ältere Telegramme ausgeblendet</div>` : ""}`;
    wrap.querySelectorAll("tr.row").forEach((tr) =>
      tr.addEventListener("click", () => {
        const s = Number(tr.dataset.seq);
        this._expanded.has(s) ? this._expanded.delete(s) : this._expanded.add(s);
        this._renderTable();
      }));
  }

  // ----------------------------------------------------------- reception

  _renderReception() {
    const c = this._content("reception");
    if (!c) return;
    const f = this._recFilter;
    c.innerHTML = `
      <p class="intro">Wie viele Telegramme jedes Geräts an welchem Gateway angekommen sind, direkt oder über einen Repeater,
        und mit welcher Signalstärke (nur Funk-Gateways wie der USB300 messen sie). Ein Telegramm, das mehrere Gateways
        empfangen, zählt einmal. „Repeater nötig“ heißt: Kein Gateway hat das Telegramm direkt empfangen.
        Gezählt wird seit dem Start von Home Assistant.</p>
      <div class="summary" id="rec-summary"></div>
      <div class="filters">
        <input type="search" id="r-text" placeholder="Gerät oder Adresse …" value="${esc(f.text)}">
        <select id="r-kind" aria-label="Auswahl">
          <option value="" ${!f.kind ? "selected" : ""}>Alle Geräte</option>
          <option value="radio" ${f.kind === "radio" ? "selected" : ""}>Nur Funkgeräte</option>
          <option value="repeater" ${f.kind === "repeater" ? "selected" : ""}>Mit Repeater-Empfang</option>
          <option value="need" ${f.kind === "need" ? "selected" : ""}>Repeater nötig</option>
          <option value="multi" ${f.kind === "multi" ? "selected" : ""}>Mehrere Gateways</option>
        </select>
      </div>
      <div class="card"><div class="table-wrap" id="rec-table"><div class="empty">Lade …</div></div></div>`;
    const upd = () => {
      this._recFilter = { text: c.querySelector("#r-text").value, kind: c.querySelector("#r-kind").value };
      this._renderReceptionTable();
    };
    c.querySelector("#r-text").addEventListener("input", upd);
    c.querySelector("#r-kind").addEventListener("change", upd);
    this._renderReceptionTable();
  }

  _renderReceptionTable() {
    const wrap = this.shadowRoot.getElementById("rec-table");
    const sum = this.shadowRoot.getElementById("rec-summary");
    if (!wrap || this._tab !== "reception") return;
    const d = this._reception;
    if (!d) { wrap.innerHTML = `<div class="empty">Lade …</div>`; return; }
    const now = Date.now() / 1000;
    const gws = d.gateways;
    const reached = (dev) => gws.filter((g) => (dev.per_gw[g.id] || 0) > 0).length;
    const usesRep = (dev) => Object.values(dev.repeated || {}).some((n) => n > 0) || Object.values(dev.copies || {}).some((n) => n > 0);
    const radio = d.devices.filter((dev) => dev.radio && !dev.echo);
    if (sum) {
      sum.innerHTML = `
        <span class="chip neutral">${fmt(d.devices.length)} Geräte</span>
        <span class="chip neutral">${fmt(radio.length)} Funkgeräte</span>
        ${gws.length > 1 ? `<span class="chip">${fmt(d.devices.filter((dev) => reached(dev) > 1).length)} an mehreren Gateways</span>` : ""}
        <span class="chip ${radio.some((dev) => dev.repeated_only) ? "warn" : "neutral"}">${fmt(radio.filter((dev) => dev.repeated_only > 0).length)} brauchen den Repeater</span>
        <span class="chip neutral">${fmt(radio.filter((dev) => usesRep(dev) && !dev.repeated_only).length)} zusätzlich über Repeater</span>`;
    }
    const t = this._recFilter.text.trim().toLowerCase();
    const k = this._recFilter.kind;
    const list = d.devices.filter((dev) =>
      (!k || (k === "radio" && dev.radio) || (k === "repeater" && usesRep(dev)) || (k === "need" && dev.repeated_only > 0) || (k === "multi" && reached(dev) > 1)) &&
      (!t || [dev.name, dev.address, dev.configured_gw_name, ...(dev.addresses || [])].some((v) => v && String(v).toLowerCase().includes(t))))
      .sort((a, b) => (a.echo - b.echo) || ((a.name || "~").localeCompare(b.name || "~")));
    if (!list.length) { wrap.innerHTML = `<div class="empty">${d.devices.length ? "Keine Geräte für diesen Filter." : "Noch keine Telegramme von konfigurierten Geräten."}</div>`; return; }

    const cell = (dev, g) => {
      const n = dev.per_gw[g.id] || 0;
      if (!n) return `<td><div class="pct none"><span class="n">–</span></div></td>`;
      const p = Math.round((n / dev.events) * 100);
      const warn = reached(dev) > 1 && p < 95;
      const lines = [];
      const dir = (dev.direct || {})[g.id] || 0, rep = (dev.repeated || {})[g.id] || 0, cop = (dev.copies || {})[g.id] || 0;
      const sig = (dev.signal || {})[g.id] || {};
      if (dir + rep > 0) {
        const parts = [];
        if (rep) parts.push(`<span class="rep">${Math.round(rep / (dir + rep) * 100)} % nur über Repeater</span>`);
        else parts.push("direkt");
        if (sig.direct) parts.push(`<span class="${sigClass(sig.direct.avg)}" title="min ${esc(sig.direct.min)} / max ${esc(sig.direct.max)} dBm">Ø ${esc(dbmText(sig.direct.avg))}</span>`);
        lines.push(parts.join(" · "));
        if (cop || sig.repeated) {
          const rp = [];
          if (cop) rp.push(`${fmt(cop)} Kopien über Repeater`);
          if (sig.repeated) rp.push(`<span class="${sigClass(sig.repeated.avg)}">Ø ${esc(dbmText(sig.repeated.avg))}</span>`);
          lines.push(rp.join(" · "));
        }
      }
      if (dev.delay_ms[g.id] !== undefined) lines.push(`${dev.echo ? "Echo" : "Ø"} +${esc(dev.delay_ms[g.id])} ms`);
      return `<td><div class="pct"><span class="bar ${warn ? "warn" : ""}"><span style="width:${p}%"></span></span>
              <span class="n">${p} %</span></div>${lines.map((l) => `<div class="rline">${l}</div>`).join("")}</td>`;
    };
    const repCell = (dev) => {
      if (!dev.radio) return `<span class="sub" title="Bus-Telegramm, kein Funk">Bus</span>`;
      if (dev.repeated_only > 0) return `<span class="badge need" title="${fmt(dev.repeated_only)} von ${fmt(dev.events)} Telegrammen kamen nur über den Repeater an">nötig · ${Math.round(dev.repeated_only / dev.events * 100)} %</span>`;
      if (usesRep(dev)) return `<span class="badge ok" title="Kommt auch über den Repeater, aber immer auch direkt an">zusätzlich</span>`;
      return `<span class="badge">nicht beteiligt</span>`;
    };
    wrap.innerHTML = `
      <table>
        <thead><tr><th>Gerät</th><th class="num" title="Ereignisse">Ereig.</th><th>Repeater</th>
          ${gws.map((g) => `<th class="num">${esc(g.name)}</th>`).join("")}
          <th class="hide-narrow">Zuletzt</th></tr></thead>
        <tbody>${list.map((dev) => `
          <tr>
            <td><span class="name" title="${esc(dev.name || dev.address)}">${esc(dev.name || `Bus-Position ${dev.address.slice(-2)}`)}${dev.role === "sender" ? ` <span class="sub" style="display:inline">(Sender)</span>` : ""}</span>
                <span class="via"><span class="mono">${esc(dev.address)}</span><span class="cfg"> · ${dev.echo ? "eigenes Telegramm, zurückgehört" : `konfiguriert an ${esc(dev.configured_gw_name)}`}</span></span></td>
            <td class="num">${fmt(dev.events)}</td>
            <td>${repCell(dev)}</td>
            ${gws.map((g) => cell(dev, g)).join("")}
            <td class="hide-narrow nowrap">${ago(dev.last, now)}</td>
          </tr>`).join("")}
        </tbody>
      </table>`;
  }

  // ----------------------------------------------------------------- bus

  _renderBus() {
    const c = this._content("bus");
    if (!c) return;
    const d = this._bus;
    if (!d) { c.innerHTML = `<div class="empty">Lade …</div>`; return; }
    if (!d.gateways.length) { c.innerHTML = `<div class="card empty">Kein Bus-Gateway (FGW14-USB / FAM14) eingerichtet.</div>`; return; }
    const now = Date.now() / 1000;
    c.innerHTML = `
      <p class="intro">Die Aktoren am 14er-Bus, erkannt an ihren Statusmeldungen. Ein Aktor erscheint grün, sobald er sich
        seit dem Start einmal gemeldet hat, also nach dem ersten Schalten. Es wird nichts abgefragt und der Bus wird nie gesperrt.</p>
      ${d.gateways.map((g) => {
        const conf = g.positions.filter((p) => p.configured).length;
        const seen = g.positions.filter((p) => p.configured && p.seen).length;
        const extra = g.positions.filter((p) => !p.configured && p.seen).length;
        return `
        <div class="card">
          <div class="card-head">
            <div class="names"><h2>${esc(g.name)}</h2>
              <div class="sub">${g.fam14_base_id ? `FAM14-Funk-ID <span class="mono">${esc(g.fam14_base_id)}</span>` : "FAM14-Funk-ID noch nicht erkannt"}</div></div>
            <div class="summary" style="margin:0">
              <span class="chip">${fmt(seen)} / ${fmt(conf)} gemeldet</span>
              ${extra ? `<span class="chip warn">${fmt(extra)} nicht konfiguriert</span>` : ""}
            </div>
          </div>
          <div class="tiles">${g.positions.map((p) => {
            const cls = p.configured ? (p.seen ? "ok" : "quiet") : "extra";
            const names = p.names.length ? p.names.join(" / ") : "nicht konfiguriert";
            const state = p.seen ? `${fmt(p.count)}× · ${ago(p.last, now)}` : "noch keine Meldung";
            const title = `${p.address}${p.radio_id ? ` · Funk ${p.radio_id}` : ""}`;
            return `<div class="tile ${cls}" title="${esc(title)}">
                <div class="pos"><b>${esc(hex2(p.position))}</b><span class="mono">${esc(p.address)}</span></div>
                <div class="tn">${esc(names)}</div>
                <div class="ts">${state}</div></div>`;
          }).join("")}</div>
          <div class="legend"><span class="l-ok">gemeldet</span><span>noch keine Meldung</span><span class="l-extra">meldet sich, aber nicht konfiguriert</span></div>
        </div>`;
      }).join("")}`;
  }
}

customElements.define("eltako-monitor-panel", EltakoMonitorPanel);
