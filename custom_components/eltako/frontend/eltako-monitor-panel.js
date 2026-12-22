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
  const d = Math.floor(h / 24);
  return d === 1 ? "vor 1 Tag" : `vor ${d} Tagen`;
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

// --------------------------------------------------------- plain language

const ROCKER = ["links unten", "links oben", "rechts unten", "rechts oben"];
const MIN_EVENTS = 10;          // fewer telegrams: no verdict on the reception

function num(v, digits = 1) {
  return Number(v).toLocaleString("de-DE", { minimumFractionDigits: 0, maximumFractionDigits: digits });
}

// Meaning of a telegram in plain German, "" if there is none.
function meaning(r) {
  const eep = r.eep || "", d = r.decoded || {};
  const byte = r.data ? parseInt(r.data.slice(0, 2), 16) : null;
  if (eep === "F6-05-02") return { 0x00: "Ruhe", 0x10: "Alarm", 0x30: "Batterie schwach" }[byte] || "";
  if (eep.startsWith("F6-02")) {
    if (byte === 0) return "losgelassen";
    if (r.device_class === "motion") return "Bewegung";
    if (byte === null || !(byte & 0x10)) return "";
    const second = byte & 0x01 ? ` + ${ROCKER[(byte >> 1) & 3]}` : "";
    return `${ROCKER[(byte >> 5) & 3]}${second} gedrückt`;
  }
  if (eep === "M5-38-08") return d.state === undefined ? "" : (d.state ? "An" : "Aus");
  if (eep === "A5-38-08") {
    if (d["switching.switching_command"] !== undefined) return d["switching.switching_command"] ? "Befehl: An" : "Befehl: Aus";
    if (d["dimming.dimming_value"] !== undefined) return `Befehl: Dimmen ${num(d["dimming.dimming_value"], 0)}`;
    return "";
  }
  if (eep === "G5-3F-7F") {
    const st = { 0x01: "fährt auf", 0x02: "fährt zu", 0x50: "ganz geschlossen", 0x70: "ganz offen" }[d.state];
    if (st) return st;
    if (d.time !== undefined) return `gestoppt nach ${num(d.time / 10)} s ${d.direction === 1 ? "auf" : "zu"}`;
    return "";
  }
  if (eep === "H5-3F-7F") {
    const cmd = { 0: "Stopp", 1: "Auf", 2: "Zu" }[d.command];
    return cmd ? `Befehl: ${cmd}${d.command && d.time ? `, ${num(d.time)} s` : ""}` : "";
  }
  if (eep === "D5-00-01") return d.contact === undefined ? "" : (d.contact ? "geschlossen" : "offen");
  if (eep === "A5-07-01") return d.pir_status_on === undefined ? "" : `${d.pir_status_on ? "Signal" : "kein Signal"}${d.support_voltage ? ` · Batterie ${num(d.support_voltage, 2)} V` : ""}`;
  if (eep.startsWith("A5-04")) {
    return [d.temperature !== undefined ? `${num(d.temperature)} °C` : "", d.humidity !== undefined ? `${num(d.humidity, 0)} % Feuchte` : ""].filter(Boolean).join(" · ");
  }
  if (eep === "A5-13-01") {
    if (d.identifier !== 1) return "Helligkeit nach Richtung";
    return [`${num(d.temperature)} °C`, `Wind ${num(d.wind_speed)} m/s`, d.rain_indication ? "Regen" : "trocken"].join(" · ");
  }
  return "";
}

const KINDS = [
  ["light", "Licht", "mdi:lightbulb-outline"],
  ["cover", "Rollo", "mdi:window-shutter"],
  ["switch", "Schalter", "mdi:power-socket-de"],
  ["button", "Taster", "mdi:gesture-tap-button"],
  ["smoke", "Rauchmelder", "mdi:smoke-detector-variant"],
  ["sensor", "Sensor", "mdi:thermometer"],
  ["climate", "Heizung", "mdi:radiator"],
];

function kindOf(dev) {
  if (dev.eep === "F6-05-02") return "smoke";
  if ((dev.eep || "").startsWith("F6-02")) return dev.device_class === "motion" ? "sensor" : "button";
  if (["light", "cover", "switch", "climate"].includes(dev.platform)) return dev.platform;
  return "sensor";
}

function iconOf(dev, kind) {
  if (kind === "sensor") {
    if (dev.device_class === "door") return "mdi:door";
    if (dev.device_class === "window") return "mdi:window-closed-variant";
    if (dev.device_class === "motion") return "mdi:motion-sensor";
    if (dev.eep === "A5-07-01") return "mdi:map-marker-account-outline";
    if (dev.eep === "A5-13-01") return "mdi:weather-partly-rainy";
  }
  return KINDS.find((k) => k[0] === kind)[2];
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
  :host(:not([narrow])) .only-narrow { display: none; }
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
  .verdict { cursor: pointer; }
  tr.detail .kv { max-width: 900px; }
  /* devices */
  .tilesum { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
  :host([narrow]) .tilesum { grid-template-columns: repeat(2, 1fr); gap: 8px; }
  .tilesum .card { padding: 12px 16px; margin: 0; }
  .tilesum .v { font-size: 24px; line-height: 1.2; font-variant-numeric: tabular-nums; }
  .tilesum .l { font-size: 13px; color: var(--secondary-text-color); }
  .warn-t { color: var(--warning-color, #ffa600); }
  .err-t { color: var(--error-color, #db4437); }
  .ok-t { color: var(--success-color, #43a047); }
  .room { display: flex; align-items: baseline; gap: 10px; margin: 24px 4px 10px; font-size: 18px; font-weight: 500; }
  .room .n { font-size: 13px; font-weight: 400; color: var(--secondary-text-color); }
  .devs { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }
  :host([narrow]) .devs { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .dev { font: inherit; color: inherit; text-align: left; cursor: pointer; padding: 12px 14px; min-width: 0; display: flex;
         flex-direction: column; gap: 6px; background: var(--ha-card-background, var(--card-background-color, #fff));
         border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0)); border-radius: var(--ha-card-border-radius, 12px); }
  .dev:hover, .dev:focus-visible { border-color: var(--primary-color); outline: none; }
  .dev.attn { border-color: var(--warning-color, #ffa600); }
  .dev.alarm { border-color: var(--error-color, #db4437); }
  .dev .top { display: flex; gap: 8px; align-items: flex-start; }
  .dev ha-icon { --mdc-icon-size: 20px; color: var(--secondary-text-color); flex: none; }
  .dev.on ha-icon { color: var(--state-light-active-color, #ff9800); }
  .dev .dn { font-size: 14px; font-weight: 500; line-height: 1.35; overflow-wrap: anywhere; }
  .dev .st { font-size: 15px; line-height: 1.35; }
  .dev .ls { font-size: 12px; color: var(--secondary-text-color); margin-top: auto; }
  .kinds { display: flex; flex-wrap: wrap; gap: 6px; }
  .kind { font: inherit; font-size: 13px; border-radius: 16px; padding: 6px 12px; cursor: pointer; color: var(--primary-text-color);
          border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); }
  .kind[aria-pressed="true"] { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
  .overlay { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center;
             z-index: 10; padding: 16px; box-sizing: border-box; }
  .dialog { background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: 16px; width: 100%; max-width: 600px;
            max-height: 90vh; overflow: auto; box-sizing: border-box; padding: 20px 24px 24px; outline: none; }
  :host([narrow]) .overlay { padding: 0; align-items: flex-end; }
  :host([narrow]) .dialog { border-radius: 16px 16px 0 0; padding: 16px; }
  .dialog .dh { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 4px; }
  .dialog h2 { margin: 0; font-size: 20px; font-weight: 500; flex: 1; line-height: 1.3; }
  .dialog h3 { margin: 20px 0 8px; font-size: 15px; font-weight: 500; }
  .dialog .big { font-size: 17px; margin: 0 0 16px; }
  .dialog .note { font-size: 14px; line-height: 1.5; margin: 0 0 16px; }
  .dialog .kv { overflow-wrap: anywhere; }
  .hist { display: grid; grid-template-columns: max-content 1fr max-content; gap: 6px 14px; font-size: 13px; }
  .hist .g { color: var(--secondary-text-color); }
  .dialog .acts { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 20px; }
  /* bus */
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; padding: 16px; }
  :host([narrow]) .tiles { padding: 8px; }
  :host([narrow]) .tile .pos .mono { display: none; }
  :host([narrow]) .bar { display: none; }
  :host([narrow]) .pct .n { min-width: 0; }
  :host([narrow]) .name { max-width: 130px; }
  :host([narrow]) .via { white-space: normal; }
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
    this._tab = "devices";
    this._devices = null;
    this._devFilter = { text: "", kind: "" };
    this._devOpen = null;
    this._recOpen = new Set();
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
    else if (this._tab === "devices" && this._devices && !this._devTimer) {
      // live states, at most 2x per second
      this._devTimer = setTimeout(() => { this._devTimer = null; this._renderDeviceList(); this._renderDialog(); }, 500);
    }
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
    clearTimeout(this._devTimer);
    this._devTimer = null;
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
    this._loadDetail();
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
      if (this._tab === "devices") {
        [this._devices, this._reception] = await Promise.all([
          this._hass.callWS({ type: "eltako/monitor/devices" }),
          this._hass.callWS({ type: "eltako/monitor/reception" }),
        ]);
        this._renderDeviceList();
        this._renderDialog();
      } else if (this._tab === "reception") {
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
        <button class="tab" role="tab" data-tab="devices">Geräte</button>
        <button class="tab" role="tab" data-tab="gateways">Gateways</button>
        <button class="tab" role="tab" data-tab="telegrams">Telegramme</button>
        <button class="tab" role="tab" data-tab="reception">Empfang</button>
        <button class="tab" role="tab" data-tab="bus">Bus</button>
      </div>
      <div class="content" id="content"></div>
      <div id="dialog"></div>`;
    const menu = document.createElement("ha-menu-button");
    menu.hass = this._hass;
    menu.narrow = this._narrow;
    this.shadowRoot.getElementById("menu").appendChild(menu);
    this._menuButton = menu;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._render(); this._loadDetail(); }));
    this.shadowRoot.addEventListener("keydown", (e) => { if (e.key === "Escape" && this._devOpen) this._closeDialog(); });
    this._render();
  }

  _render() {
    if (!this._built) return;
    this.shadowRoot.querySelectorAll(".tab").forEach((b) =>
      b.setAttribute("aria-selected", String(b.dataset.tab === this._tab)));
    this._renderHeader();
    if (this._tab !== "devices" && this._devOpen) this._closeDialog();
    if (this._tab === "devices") this._renderDevices();
    else if (this._tab === "gateways") this._renderGateways();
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

  // ------------------------------------------------------------- devices

  _state(id) { return this._hass && this._hass.states[id]; }

  _fmtState(st) {
    try { return this._hass.formatEntityState(st); }
    catch (e) { return `${st.state}${st.attributes.unit_of_measurement ? ` ${st.attributes.unit_of_measurement}` : ""}`; }
  }

  // {text, on, level} - level: "" | "warn" | "alarm"
  _deviceState(dev) {
    const kind = kindOf(dev);
    const states = dev.entities.map((id) => this._state(id)).filter(Boolean);
    const domain = (d) => states.find((s) => s.entity_id.startsWith(`${d}.`));
    const cls = (c) => states.find((s) => s.attributes.device_class === c);
    const gone = states.length > 0 && states.every((s) => s.state === "unavailable");
    const problem = dev.problem ? "warn" : "";

    if (kind === "smoke") {
      const smoke = cls("smoke"), battery = cls("battery");
      if (smoke && smoke.state === "on") return { text: "Alarm", level: "alarm" };
      if (battery && battery.state === "on") return { text: "Batterie schwach", level: "warn" };
      if (dev.problem) return { text: "Meldet sich nicht", level: "warn" };
      return dev.last ? { text: "Ruhe", level: "" } : { text: "Noch keine Meldung", level: "" };
    }
    if (gone) return { text: "Nicht verfügbar", level: "warn" };
    if (kind === "button") {
      const m = dev.last_telegram ? meaning(dev.last_telegram) : "";
      return { text: m ? `Zuletzt ${m.replace(" gedrückt", "")}` : (dev.last ? "–" : "Noch nicht gedrückt"), level: "" };
    }
    const main = ["light", "cover", "switch", "climate"].includes(kind) ? domain(kind) : null;
    if (main) {
      if (["unknown", "unavailable"].includes(main.state)) return { text: "Zustand unbekannt", level: "" };
      if (kind === "cover") {
        const pos = main.attributes.current_position;
        if (main.state === "opening") return { text: "Fährt auf", level: "" };
        if (main.state === "closing") return { text: "Fährt zu", level: "" };
        if (main.state === "closed") return { text: "Geschlossen", level: "" };
        return { text: pos === undefined || pos === null || pos === 100 ? "Offen" : `Offen, ${Math.round(pos)} %`, level: "" };
      }
      if (kind === "climate") return { text: this._fmtState(main), level: "" };
      const b = main.attributes.brightness;
      const on = main.state === "on";
      return { text: on ? (b ? `An, ${Math.round(b / 2.55)} %` : "An") : "Aus", on, level: "" };
    }
    if (dev.eep === "A5-07-01") {
      const p = states.find((s) => s.entity_id.startsWith("binary_sensor.") && ["presence", "occupancy", "motion"].includes(s.attributes.device_class))
        || states.find((s) => s.entity_id.includes("presence"));
      if (p && ["on", "off"].includes(p.state)) return { text: p.state === "on" ? "Anwesend" : "Abwesend", level: "" };
    }
    const order = ["temperature", "humidity", "wind_speed", "illuminance"];
    const values = states.filter((s) => s.attributes.unit_of_measurement && !["unknown", "unavailable"].includes(s.state))
      .sort((a, b) => ((order.indexOf(a.attributes.device_class) + 9) % 9) - ((order.indexOf(b.attributes.device_class) + 9) % 9));
    if (values.length) return { text: values.slice(0, 2).map((s) => this._fmtState(s)).join(" · "), level: problem };
    const bin = domain("binary_sensor");
    if (bin && ["on", "off"].includes(bin.state)) {
      if (["door", "window", "opening", "garage_door"].includes(bin.attributes.device_class)) return { text: bin.state === "on" ? "Offen" : "Geschlossen", level: problem };
      if (bin.attributes.device_class === "motion") return { text: bin.state === "on" ? "Bewegung" : "Keine Bewegung", level: problem };
      return { text: this._fmtState(bin), level: problem };
    }
    return { text: dev.last ? "–" : "Noch keine Meldung", level: problem };
  }

  _renderDevices() {
    const c = this._content("devices");
    if (!c) return;
    const f = this._devFilter;
    c.innerHTML = `
      <div class="tilesum" id="dev-sum"></div>
      <div class="filters">
        <input type="search" id="d-text" placeholder="Gerät, Raum oder Adresse …" aria-label="Geräte suchen" value="${esc(f.text)}">
        <div class="kinds" id="d-kinds"></div>
      </div>
      <div id="dev-list"><div class="empty">Lade …</div></div>`;
    this._devHtml = "";
    c.querySelector("#d-text").addEventListener("input", (e) => { this._devFilter.text = e.target.value; this._renderDeviceList(); });
    c.querySelector("#d-kinds").addEventListener("click", (e) => {
      const b = e.target.closest("[data-kind]");
      if (!b) return;
      this._devFilter.kind = b.dataset.kind;
      this._renderDeviceList();
    });
    c.querySelector("#dev-list").addEventListener("click", (e) => {
      const b = e.target.closest("[data-key]");
      if (b) this._openDialog(b.dataset.key);
    });
    this._renderDeviceList();
  }

  _card(x, now) {
    const { dev, kind, st } = x;
    const cls = st.level === "alarm" ? "alarm" : (st.level === "warn" ? "attn" : "");
    const tcls = st.level === "alarm" ? "err-t" : (st.level === "warn" ? "warn-t" : "");
    const last = dev.last ? `${ago(dev.last, now)}${dev.problem === "silent" ? ", länger als üblich" : ""}`
      : (dev.problem === "never" ? "noch nie gemeldet" : "noch keine Meldung");
    return `<button class="dev ${cls} ${st.on ? "on" : ""}" data-key="${esc(dev.key)}">
        <span class="top"><ha-icon icon="${iconOf(dev, kind)}"></ha-icon><span class="dn">${esc(dev.name)}</span></span>
        <span class="st ${tcls}">${esc(st.text)}</span>
        <span class="ls">${esc(last)}</span></button>`;
  }

  _renderDeviceList() {
    const c = this._content("devices");
    const list = c && c.querySelector("#dev-list");
    if (!list || !this._devices) return;
    const now = Date.now() / 1000;
    const all = this._devices.devices.map((dev) => ({ dev, kind: kindOf(dev), st: this._deviceState(dev) }));
    const attention = all.filter((x) => x.st.level);
    const midnight = new Date().setHours(0, 0, 0, 0) / 1000;
    const gws = (this._overview && this._overview.gateways) || [];
    const up = gws.filter((g) => g.connected).length;
    const sum = (v, l, cl = "") => `<div class="card"><div class="v ${cl}">${v}</div><div class="l">${l}</div></div>`;
    c.querySelector("#dev-sum").innerHTML =
      sum(fmt(all.length), "Geräte") +
      sum(`${up} / ${gws.length}`, "Gateways verbunden", up === gws.length ? "ok-t" : "err-t") +
      sum(fmt(all.filter((x) => x.dev.last >= midnight).length), "heute gemeldet") +
      sum(fmt(attention.length), "bitte prüfen", attention.length ? "warn-t" : "");

    const f = this._devFilter;
    const kinds = KINDS.filter((k) => all.some((x) => x.kind === k[0]));
    const kindHtml = [["", "Alle"], ...kinds].map(([k, label]) =>
      `<button class="kind" data-kind="${k}" aria-pressed="${f.kind === k}">${label}${k ? ` ${all.filter((x) => x.kind === k).length}` : ""}</button>`).join("");
    const kindEl = c.querySelector("#d-kinds");
    if (kindEl.dataset.html !== kindHtml) { kindEl.innerHTML = kindHtml; kindEl.dataset.html = kindHtml; }

    const t = f.text.trim().toLowerCase();
    const match = (x) => (!f.kind || x.kind === f.kind) &&
      (!t || [x.dev.name, x.dev.area || "Ohne Raum", x.dev.address, x.dev.eep].some((v) => v && v.toLowerCase().includes(t)));
    const byName = (a, b) => a.dev.name.localeCompare(b.dev.name, "de");
    const shown = all.filter(match);
    const rooms = new Map();
    for (const x of shown) {
      const room = x.dev.area || "";
      if (!rooms.has(room)) rooms.set(room, []);
      rooms.get(room).push(x);
    }
    const kindPos = (x) => KINDS.findIndex((k) => k[0] === x.kind);
    const section = (title, items) => `
      <div class="room">${esc(title)}<span class="n">${items.length} ${items.length === 1 ? "Gerät" : "Geräte"}</span></div>
      <div class="devs">${items.map((x) => this._card(x, now)).join("")}</div>`;
    const check = shown.filter((x) => x.st.level).sort(byName);
    let html = check.length ? section("Bitte prüfen", check) : "";
    html += [...rooms.entries()]
      .sort((a, b) => (a[0] === "") - (b[0] === "") || a[0].localeCompare(b[0], "de"))
      .map(([room, items]) => section(room || "Ohne Raum", items.sort((a, b) => kindPos(a) - kindPos(b) || byName(a, b)))).join("");
    if (!html) html = `<div class="empty">Kein Gerät für diese Auswahl.</div>`;
    if (html === this._devHtml) return;      // nothing changed: keep focus and hover
    const focus = this.shadowRoot.activeElement && this.shadowRoot.activeElement.dataset.key;
    this._devHtml = html;
    list.innerHTML = html;
    if (focus && !this._devOpen) { const el = [...list.querySelectorAll("[data-key]")].find((e) => e.dataset.key === focus); if (el) el.focus({ preventScroll: true }); }
  }

  _openDialog(key) {
    this._devOpen = key;
    const host = this.shadowRoot.getElementById("dialog");
    host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true" aria-label="Gerätedetails" tabindex="-1"></div></div>`;
    host.querySelector(".overlay").addEventListener("click", (e) => {
      if (e.target.classList.contains("overlay") || e.target.closest("[data-close]")) { this._closeDialog(); return; }
      const dev = this._devices.devices.find((d) => d.key === this._devOpen);
      if (e.target.closest("[data-ha]")) {
        history.pushState(null, "", `/config/devices/device/${dev.device_id}`);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      } else if (e.target.closest("[data-tel]")) {
        this._filter = { ...this._filter, gw: "", dir: "", text: dev.name, unknown: false };
        this._tab = "telegrams";
        this._render();
      }
    });
    this._dlgHtml = "";
    this._renderDialog();
    host.querySelector(".dialog").focus();
  }

  _closeDialog() {
    const key = this._devOpen;
    this._devOpen = null;
    this.shadowRoot.getElementById("dialog").innerHTML = "";
    const el = [...this.shadowRoot.querySelectorAll(".dev")].find((e) => e.dataset.key === key);
    if (el) el.focus({ preventScroll: true });
  }

  _renderDialog() {
    const box = this.shadowRoot && this.shadowRoot.querySelector("#dialog .dialog");
    if (!box || !this._devOpen || !this._devices) return;
    const dev = this._devices.devices.find((d) => d.key === this._devOpen);
    if (!dev) { this._closeDialog(); return; }
    const now = Date.now() / 1000;
    const st = this._deviceState(dev);
    const senderKey = dev.sender ? `${dev.gw}:${dev.sender}` : null;
    const seen = new Set();
    const hist = [];
    for (const r of this._rows.slice().reverse()) {          // one line per event
      if ((r.key !== dev.key && r.key !== senderKey) || (r.event && seen.has(r.event))) continue;
      if (r.event) seen.add(r.event);
      hist.push(r);
    }
    hist.reverse();
    const rec = this._reception && this._reception.devices.find((d) => d.key === dev.key);
    const v = rec ? this._verdict(rec) : null;
    let note = "";
    if (dev.problem === "silent") note = `Dieses Gerät meldet sich normalerweise öfter. Prüfe Batterie, Stromversorgung und Reichweite.`;
    if (dev.problem === "never") note = `Seit das Panel beobachtet, kam von dieser Adresse nichts an. Prüfe Adresse und Gateway in der Konfiguration, danach Batterie und Reichweite.`;
    const html = `
      <div class="dh"><h2>${esc(dev.name)}</h2><button class="btn" data-close>Schließen</button></div>
      <p class="big ${st.level === "alarm" ? "err-t" : (st.level ? "warn-t" : "")}">${esc(st.text)}</p>
      ${note ? `<p class="note">${note}</p>` : ""}
      <div class="kv">
        <span class="k">Zuletzt gemeldet</span><span>${dev.last ? `${esc(new Date(dev.last * 1000).toLocaleString("de-DE"))} (${ago(dev.last, now)})` : "noch keine Meldung"}</span>
        <span class="k">Raum</span><span>${esc(dev.area || "nicht zugeordnet")}</span>
        <span class="k">Adresse</span><span class="mono">${esc(dev.address)}</span>
        ${dev.sender ? `<span class="k">Sender-Adresse</span><span class="mono">${esc(dev.sender)}</span>` : ""}
        <span class="k">EEP</span><span>${esc(dev.eep || "–")}</span>
        <span class="k">Gateway</span><span>${esc(dev.gw_name)}</span>
        <span class="k">Empfang</span><span>${v ? `${esc(v.label)}, ${esc(v.why)}` : "noch keine Telegramme gezählt"}</span>
      </div>
      <h3>Letzte Telegramme</h3>
      ${hist.length ? `<div class="hist">${hist.slice(0, 10).map((r) => `
        <span class="mono">${clock(r.ts).slice(0, 8)}</span><span>${esc(meaning(r) || r.data || "")}</span><span class="g">${r.dir === "tx" ? "gesendet" : esc(r.gw_name)}</span>`).join("")}</div>`
        : `<p class="hint" style="margin:0">Keine unter den letzten ${MAX_ROWS} Telegrammen.</p>`}
      <div class="acts">
        ${dev.device_id ? `<button class="btn" data-ha>In Home Assistant öffnen</button>` : ""}
        <button class="btn" data-tel>Alle Telegramme</button>
      </div>`;
    if (html === this._dlgHtml) return;
    const active = this.shadowRoot.activeElement;
    const sel = active && ["data-close", "data-ha", "data-tel"].find((a) => active.hasAttribute(a));
    this._dlgHtml = html;
    box.innerHTML = html;
    if (sel) { const el = box.querySelector(`[${sel}]`); if (el) el.focus({ preventScroll: true }); }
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
      try { await this._hass.callWS({ type: "eltako/monitor/clear", scope: "telegrams" }); } catch (e) { /* ignore */ }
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
      (!t || [r.address, r.name, r.type, r.gw_name, r.data, r.eep, r.bus_address, meaning(r)].some((v) => v && String(v).toLowerCase().includes(t)));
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
          <td>${this._nameCell(best)}${meaning(best) ? `<span class="via only-narrow">${esc(meaning(best))}</span>` : ""}</td>
          <td class="hide-narrow">${esc(r.type)}</td>
          <td class="mono hide-narrow">${esc(r.data || "")}</td>
          <td class="hide-narrow">${meaning(best) ? esc(meaning(best)) : `<span class="dec">${esc(decodedText(best.decoded))}</span>`}</td>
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
          <th class="hide-narrow">Typ</th><th class="hide-narrow">Daten</th><th class="hide-narrow">Bedeutung</th>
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

  // Verdict on the reception of a device; counts instead of percentages.
  _verdict(dev) {
    const radio = dev.radio_events || 0;
    const sig = Object.values(dev.signal || {}).map((x) => x.direct && x.direct.avg).filter((x) => x !== undefined && x !== null);
    const best = sig.length ? Math.max(...sig) : null;
    if (dev.echo) return { id: "echo", cls: "", label: "Eigener Befehl", why: "zurückgehört" };
    if (!dev.radio) return { id: "bus", cls: "", label: "Nur Bus", why: "kein Funk beteiligt" };
    if (dev.events < MIN_EVENTS) return { id: "few", cls: "", label: "Zu wenig Daten", why: `erst ${fmt(dev.events)} von mindestens ${MIN_EVENTS} Telegrammen` };
    if (!radio) return { id: "few", cls: "", label: "Nicht beurteilbar", why: "kommt nur über den Bus an" };
    if (dev.repeated_only / radio >= 0.05) return { id: "need", cls: "need", label: "Repeater nötig", why: `${fmt(dev.repeated_only)} von ${fmt(radio)} kamen nur über den Repeater` };
    if (best !== null && best < -85) return { id: "weak", cls: "need", label: "Schwach", why: `im Mittel ${dbmText(best)}` };
    return { id: "good", cls: "ok", label: "Gut", why: best !== null ? `im Mittel ${dbmText(best)}` : "direkt empfangen" };
  }

  _renderReception() {
    const c = this._content("reception");
    if (!c) return;
    const f = this._recFilter;
    c.innerHTML = `
      <p class="intro">Welches Gateway wie viele Telegramme eines Geräts gehört hat. Ein Telegramm, das kein Gateway empfängt,
        taucht hier nicht auf: Vergleiche bei einem Test deshalb die Zahl der Telegramme mit der Zahl deiner Auslösungen.
        Tippe auf eine Zeile für Signalstärke und Repeater.</p>
      <p class="intro" id="rec-since"></p>
      <div class="filters">
        <input type="search" id="r-text" placeholder="Gerät oder Adresse …" aria-label="Gerät suchen" value="${esc(f.text)}">
        <select id="r-kind" aria-label="Auswahl">
          ${[["", "Alle Geräte"], ["radio", "Nur Funkgeräte"], ["need", "Repeater nötig"], ["weak", "Schwach"], ["few", "Zu wenig Daten"]].map(([k, l]) =>
            `<option value="${k}" ${f.kind === k ? "selected" : ""}>${l}</option>`).join("")}
        </select>
        <button class="btn" id="r-reset">Zählung neu starten</button>
      </div>
      <div class="card"><div class="table-wrap" id="rec-table"><div class="empty">Lade …</div></div></div>`;
    const upd = () => {
      this._recFilter = { text: c.querySelector("#r-text").value, kind: c.querySelector("#r-kind").value };
      this._renderReceptionTable();
    };
    c.querySelector("#r-text").addEventListener("input", upd);
    c.querySelector("#r-kind").addEventListener("change", upd);
    c.querySelector("#r-reset").addEventListener("click", async () => {
      try { await this._hass.callWS({ type: "eltako/monitor/clear", scope: "reception" }); } catch (e) { /* shown by the overview */ }
      this._recOpen.clear();
      this._loadDetail();
    });
    this._renderReceptionTable();
  }

  _renderReceptionTable() {
    const wrap = this.shadowRoot.getElementById("rec-table");
    if (!wrap || this._tab !== "reception") return;
    const d = this._reception;
    if (!d) return;
    const now = Date.now() / 1000;
    const gws = d.gateways;
    const since = this.shadowRoot.getElementById("rec-since");
    if (since) {
      const bus = gws.filter((g) => g.is_bus);
      const rep = !bus.length ? "" : (bus.some((g) => g.repeat_seen)
        ? " Der FAM14 gibt den Wiederholungszähler auf den Bus weiter."
        : " Vom FAM14 kam bisher kein Wiederholungszähler. Ob der Repeater nötig ist, wird nur am Funk-Gateway beurteilt.");
      since.textContent = `Gezählt seit ${new Date(d.since * 1000).toLocaleString("de-DE")}.${rep}`;
    }
    const t = this._recFilter.text.trim().toLowerCase();
    const k = this._recFilter.kind;
    const list = d.devices.map((dev) => ({ dev, v: this._verdict(dev) })).filter(({ dev, v }) =>
      (!k || (k === "radio" ? dev.radio && !dev.echo : v.id === k)) &&
      (!t || [dev.name, dev.address, dev.configured_gw_name].some((x) => x && String(x).toLowerCase().includes(t))))
      .sort((a, b) => (a.dev.echo - b.dev.echo) || (a.dev.name || "~").localeCompare(b.dev.name || "~", "de"));
    if (!list.length) { wrap.innerHTML = `<div class="empty">${d.devices.length ? "Keine Geräte für diesen Filter." : "Seit dem Start der Zählung kam noch kein Telegramm an."}</div>`; return; }
    const detail = (dev) => gws.filter((g) => dev.per_gw[g.id]).map((g) => {
      const sig = (dev.signal || {})[g.id] || {};
      const dir = (dev.direct || {})[g.id] || 0, rep = (dev.repeated || {})[g.id] || 0, cop = (dev.copies || {})[g.id] || 0;
      const parts = [`${fmt(dev.per_gw[g.id])} von ${fmt(dev.events)} Telegrammen`];
      if (!g.is_bus && dir + rep) parts.push(`${fmt(dir)} direkt, ${fmt(rep)} nur über Repeater, ${fmt(cop)} zusätzlich über Repeater`);
      if (sig.direct) parts.push(`direkt im Mittel ${dbmText(sig.direct.avg)} (${dbmText(sig.direct.min)} bis ${dbmText(sig.direct.max)})`);
      if (sig.repeated) parts.push(`über Repeater im Mittel ${dbmText(sig.repeated.avg)}`);
      if (dev.delay_ms[g.id] !== undefined) parts.push(`im Mittel ${fmt(dev.delay_ms[g.id])} ms später`);
      return `<span class="k">${esc(g.name)}</span><span>${parts.map(esc).join("<br>")}</span>`;
    }).join("");
    const cols = 4 + gws.length;
    wrap.innerHTML = `
      <table>
        <thead><tr><th>Gerät</th><th>Empfang</th><th class="num hide-narrow">Telegramme</th>
          ${gws.map((g) => `<th class="num">${esc(this._narrow ? g.name.replace("Gateway ", "GW ") : g.name)}</th>`).join("")}
          <th class="hide-narrow">Zuletzt</th></tr></thead>
        <tbody>${list.map(({ dev, v }) => `
          <tr class="row" data-key="${esc(dev.key)}">
            <td><span class="name" title="${esc(dev.name || dev.address)}">${esc(dev.name || `Bus-Position ${dev.address.slice(-2)}`)}</span>
                <span class="via mono">${esc(dev.address)}</span></td>
            <td><span class="badge ${v.cls}">${esc(v.label)}</span><span class="via hide-narrow">${esc(v.why)}</span></td>
            <td class="num hide-narrow">${fmt(dev.events)}</td>
            ${gws.map((g) => `<td class="num nowrap">${dev.per_gw[g.id] ? `${fmt(dev.per_gw[g.id])} / ${fmt(dev.events)}` : "–"}</td>`).join("")}
            <td class="hide-narrow nowrap">${ago(dev.last, now)}</td>
          </tr>${this._recOpen.has(dev.key) ? `<tr class="detail"><td colspan="${cols}"><div class="kv">${detail(dev)}</div></td></tr>` : ""}`).join("")}
        </tbody>
      </table>`;
    wrap.querySelectorAll("tr.row").forEach((tr) => tr.addEventListener("click", () => {
      const key = tr.dataset.key;
      this._recOpen.has(key) ? this._recOpen.delete(key) : this._recOpen.add(key);
      this._renderReceptionTable();
    }));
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
