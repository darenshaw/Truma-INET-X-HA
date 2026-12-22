/*
 * truma-timers-card
 *
 * Up to ten Home Assistant timers for the Alde, edited in place. The panel's
 * own timers are read-only over BLE, so these live in Home Assistant instead
 * (timers.py / timer_logic.py) and this card is their editor:
 *
 *   - tap a timer to open it, change it, Save
 *   - the switch arms or disarms it
 *   - Delete asks first
 *   - an overlap over the same function (heating/heating, water/water, or
 *     "both" against either) is shown in red; the later start takes priority
 *     once confirmed. Heating against water is no overlap.
 *
 * Timers send their settings once at the start and switch off at the end. They
 * never re-send in between, so the Alde's load monitor and changes made by
 * hand are left alone -- the card says so.
 *
 * Install: nothing to do. The integration serves this file and registers it
 * with the frontend, like the dial card.
 *
 * Usage:
 *   type: custom:truma-timers-card
 *   title: Heating timers   # optional
 *   entry_id: ...           # optional, only with more than one panel
 */

const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MODE_LABELS = { heating: "Heating", water: "Hot water", both: "Heating and water" };
const MODE_ICONS = { heating: "mdi:radiator", water: "mdi:water-boiler", both: "mdi:home-thermometer" };
const POLL_MS = 30000;

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const toF = (c) => Math.round((c * 9) / 5 + 32);

function daysText(days) {
  const on = days.map((d, i) => (d ? i : -1)).filter((i) => i >= 0);
  if (on.length === 7) return "Every day";
  if (on.join() === "0,1,2,3,4") return "Weekdays";
  if (on.join() === "5,6") return "Weekends";
  return on.map((i) => DAY_LABELS[i]).join(", ");
}

function summary(t) {
  const parts = [`${t.start}–${t.end}`, daysText(t.days), MODE_LABELS[t.mode]];
  if (t.mode !== "water" && t.temperature != null) parts.push(`${t.temperature} °C (${toF(t.temperature)} °F)`);
  const energy = [t.priority + " first"];
  if (t.electric !== "off") energy.push(t.electric);
  if (t.gas === false) energy.push("gas off");
  parts.push(energy.join(", "));
  return parts.join(" · ");
}

class TrumaTimersCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = null;
    this._error = null;
    this._openId = null; // timer id being edited, or "new"
    this._draft = null;
    this._formError = null;
    this._conflicts = null;
    this._confirmDelete = false;
    this._busy = false;
    this.shadowRoot.addEventListener("click", (e) => this._onClick(e));
    this.shadowRoot.addEventListener("change", (e) => this._onChange(e));
    this.shadowRoot.addEventListener("input", (e) => this._onChange(e));
  }

  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "entry_id", selector: { config_entry: { integration: "truma_inetx" } } },
      ],
    };
  }

  setConfig(config) {
    this._config = config || {};
    this._render();
  }

  getCardSize() {
    return 2 + (this._state?.timers?.length || 0);
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load();
  }

  connectedCallback() {
    this._timer = setInterval(() => {
      if (!this._openId && !this._busy) this._load();
    }, POLL_MS);
    if (this._hass) this._load();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  _ws(type, extra = {}) {
    const msg = { type: `truma_inetx/timers/${type}`, ...extra };
    if (this._config?.entry_id) msg.entry_id = this._config.entry_id;
    return this._hass.callWS(msg);
  }

  async _load() {
    if (!this._hass) return;
    try {
      this._state = await this._ws("list");
      this._error = null;
    } catch (err) {
      this._error = err?.message || String(err);
    }
    this._render();
  }

  _newDraft() {
    const o = this._state.options;
    return {
      name: "",
      start: "07:00",
      end: "08:00",
      days: [true, true, true, true, true, true, true],
      mode: "heating",
      temperature: 21,
      priority: o.priority.includes("Gas") ? "Gas" : o.priority[0],
      electric: o.electric.includes("1 kW") ? "1 kW" : o.electric[0],
      gas: true,
      enabled: true,
    };
  }

  _open(id) {
    if (this._openId === id) {
      this._close();
      return;
    }
    this._openId = id;
    const timer = this._state.timers.find((t) => t.id === id);
    this._draft = id === "new" ? this._newDraft() : JSON.parse(JSON.stringify(timer));
    if (this._draft.temperature == null) this._draft.temperature = 21;
    this._formError = null;
    this._conflicts = null;
    this._confirmDelete = false;
    this._render();
  }

  _close() {
    this._openId = null;
    this._draft = null;
    this._formError = null;
    this._conflicts = null;
    this._confirmDelete = false;
    this._render();
  }

  _onChange(e) {
    const field = e.target.dataset?.field;
    if (!field || !this._draft) return;
    if (field === "gas") this._draft.gas = e.target.checked;
    else if (field === "temperature") this._draft.temperature = parseFloat(e.target.value);
    else this._draft[field] = e.target.value;
    // Only the parts that depend on the value are redrawn; typing must not
    // lose focus, so text and time fields never trigger a render.
    if (e.type === "change" && (field === "mode" || field === "temperature")) this._render();
    if (this._conflicts) {
      this._conflicts = null;
      this._render();
    }
  }

  async _onClick(e) {
    const el = e.target.closest("[data-action]");
    if (!el || this._busy) return;
    const { action, id, day } = el.dataset;
    if (action === "open") return this._open(id);
    if (action === "add") return this._open("new");
    if (action === "cancel") return this._close();
    if (action === "day") {
      this._draft.days[Number(day)] = !this._draft.days[Number(day)];
      this._conflicts = null;
      return this._render();
    }
    if (action === "toggle-all") {
      return this._run(() => this._ws("enable_all", { enabled: el.checked }));
    }
    if (action === "toggle") {
      e.stopPropagation();
      return this._run(() => this._ws("enable", { timer_id: id, enabled: el.checked }));
    }
    if (action === "ask-delete") {
      this._confirmDelete = true;
      return this._render();
    }
    if (action === "keep") {
      this._confirmDelete = false;
      return this._render();
    }
    if (action === "delete") {
      const ok = await this._run(() => this._ws("delete", { timer_id: this._openId }));
      if (ok) this._close();
      return;
    }
    if (action === "save" || action === "confirm-save") return this._save(action === "confirm-save");
  }

  async _run(call) {
    this._busy = true;
    try {
      const result = await call();
      if (result?.state) this._state = result.state;
      this._error = null;
      return result || true;
    } catch (err) {
      this._error = err?.message || String(err);
      return null;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  async _save(confirmed) {
    const timer = { ...this._draft };
    if (this._openId === "new") delete timer.id;
    if (timer.mode === "water") timer.temperature = null;
    const result = await this._run(() => this._ws("save", { timer, confirm_overlap: confirmed }));
    if (!result) return;
    if (result.saved) return this._close();
    this._formError = result.error || null;
    this._conflicts = result.conflicts || null;
    this._render();
  }

  _editor() {
    const d = this._draft;
    const o = this._state.options;
    const heats = d.mode !== "water";
    const opt = (values, current) =>
      values.map((v) => `<option value="${esc(v)}" ${v === current ? "selected" : ""}>${esc(v)}</option>`).join("");
    const conflictBox = this._conflicts
      ? `<div class="warn">
           ${this._conflicts
             .map((c) => `This overlaps “${esc(c.name)}” (${esc(MODE_LABELS[c.mode].toLowerCase())}, ${esc(c.start)}–${esc(c.end)}).`)
             .join("<br>")}
           The later timer will take priority. OK to confirm?
           <div class="row-end"><button data-action="cancel">Cancel</button><button class="danger" data-action="confirm-save">Confirm</button></div>
         </div>`
      : "";
    const deleteBox = this._confirmDelete
      ? `<div class="warn">This will delete “${esc(d.name)}”. OK to confirm?
           <div class="row-end"><button data-action="keep">Cancel</button><button class="danger" data-action="delete">Delete</button></div>
         </div>`
      : "";
    return `
      <div class="editor">
        <label class="wide">Name<input data-field="name" maxlength="40" value="${esc(d.name)}" placeholder="Morning warm-up"></label>
        <label>Start<input type="time" data-field="start" value="${esc(d.start)}"></label>
        <label>End<input type="time" data-field="end" value="${esc(d.end)}"></label>
        <label>Mode<select data-field="mode">
          ${Object.entries(MODE_LABELS).map(([k, v]) => `<option value="${k}" ${k === d.mode ? "selected" : ""}>${v}</option>`).join("")}
        </select></label>
        ${heats ? `<label>Temperature<input type="number" data-field="temperature" min="${o.temp_min}" max="${o.temp_max}" step="0.5" value="${esc(d.temperature)}"><span class="hint">°C · ${toF(d.temperature || 0)} °F</span></label>` : `<div></div>`}
        <label>Priority<select data-field="priority">${opt(o.priority, d.priority)}</select></label>
        <label>Electric<select data-field="electric">${opt(o.electric, d.electric)}</select></label>
        ${o.has_gas ? `<label class="check"><input type="checkbox" data-field="gas" ${d.gas ? "checked" : ""}> Gas on${d.gas == null ? ` <span class="hint">Not set: gas is left as it is</span>` : ""}</label>` : ""}
        <div class="days wide">${DAY_LABELS.map((l, i) => `<button class="day ${d.days[i] ? "on" : ""}" data-action="day" data-day="${i}">${l}</button>`).join("")}</div>
        ${d.end <= d.start ? `<div class="hint wide">Ends the next day</div>` : ""}
        ${this._formError ? `<div class="error wide">${esc(this._formError)}</div>` : ""}
        <div class="wide">${conflictBox}${deleteBox}</div>
        <div class="row-end wide">
          ${this._openId !== "new" ? `<button class="danger left" data-action="ask-delete">Delete</button>` : ""}
          <button data-action="cancel">Cancel</button>
          <button class="primary" data-action="save">Save</button>
        </div>
      </div>`;
  }

  _row(t) {
    const open = this._openId === t.id;
    const running = t.running?.length ? `<span class="badge">Running</span>` : "";
    const failed = t.last_run?.errors?.length
      ? `<div class="error small">Last ${esc(t.last_run.what)} ${esc(t.last_run.at.slice(11, 16))} with errors: ${esc(t.last_run.errors.join("; "))}</div>`
      : "";
    return `
      <div class="timer ${open ? "open" : ""}">
        <div class="head" data-action="open" data-id="${esc(t.id)}">
          <ha-icon icon="${MODE_ICONS[t.mode]}"></ha-icon>
          <div class="text">
            <div class="name">${esc(t.name)} ${running}</div>
            <div class="sub">${esc(summary(t))}</div>
            ${failed}
          </div>
          <input type="checkbox" role="switch" class="toggle" data-action="toggle" data-id="${esc(t.id)}" ${t.enabled ? "checked" : ""} aria-label="Timer on">
        </div>
        ${open ? this._editor() : ""}
      </div>`;
  }

  _render() {
    if (!this.shadowRoot) return;
    const title = esc(this._config?.title || "Truma timers");
    const s = this._state;
    let body;
    if (!s) {
      body = this._error ? `<div class="error">${esc(this._error)}</div>` : `<div class="sub">Loading…</div>`;
    } else {
      const missing = s.options.missing.filter((r) => r !== "gas");
      body = `
        ${s.timers.length ? `<label class="master"><span>All timers</span><input type="checkbox" role="switch" class="toggle" data-action="toggle-all" ${s.all_enabled === false ? "" : "checked"} aria-label="All timers on"></label>` : ""}
        ${s.all_enabled === false ? `<div class="paused">All timers are paused. None will start until you turn them back on.</div>` : ""}
        ${missing.length ? `<div class="error">This vehicle has no ${esc(missing.join(", "))} entity, so timers can't control it.</div>` : ""}
        ${s.timers.length ? s.timers.map((t) => this._row(t)).join("") : (this._openId === "new" ? "" : `<div class="sub empty">Add a timer to heat the van or the water on a schedule.</div>`)}
        ${this._openId === "new" ? `<div class="timer open"><div class="head"><ha-icon icon="mdi:timer-plus-outline"></ha-icon><div class="text"><div class="name">New timer</div></div></div>${this._editor()}</div>` : ""}
        ${this._openId !== "new" && s.timers.length < s.max ? `<button class="add" data-action="add">+ Add timer</button>` : ""}
        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}
        <div class="note">Timers set things at the start and switch off at the end. They won't override the Alde's load monitor or manual changes in between.</div>`;
    }
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 16px; }
        .title { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; }
        .title h2 { margin: 0; font-size: 18px; font-weight: 500; }
        .sub, .hint, .note, .count { color: var(--secondary-text-color, #727272); font-size: 13px; }
        .note { margin-top: 12px; font-size: 12px; }
        .empty { padding: 12px 0; }
        .timer { border-top: 1px solid var(--divider-color, #e0e0e0); }
        .head { display: flex; align-items: center; gap: 12px; padding: 10px 0; cursor: pointer; }
        .head ha-icon { color: var(--state-climate-heat-color, var(--primary-color, #03a9f4)); }
        .text { flex: 1; min-width: 0; }
        .name { font-weight: 500; }
        .badge { font-size: 11px; padding: 2px 6px; border-radius: 8px; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); margin-left: 6px; }
        .toggle { appearance: none; -webkit-appearance: none; flex: none; position: relative; margin: 0 4px; width: 44px; height: 24px; border-radius: 12px; cursor: pointer; background: var(--switch-unchecked-track-color, var(--disabled-color, #9e9e9e)); transition: background 0.2s; }
        .toggle::after { content: ""; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border-radius: 50%; background: var(--switch-unchecked-button-color, #fafafa); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.4); transition: transform 0.2s, background 0.2s; }
        .toggle:checked { background: var(--switch-checked-track-color, var(--primary-color, #03a9f4)); }
        .toggle:checked::after { transform: translateX(20px); background: var(--switch-checked-button-color, #fff); }
        .toggle:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
        .editor { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; padding: 0 0 12px; }
        .editor .wide { grid-column: 1 / -1; }
        label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--secondary-text-color, #727272); }
        label.check { flex-direction: row; align-items: center; gap: 8px; font-size: 14px; color: var(--primary-text-color); }
        input, select { font: inherit; font-size: 14px; padding: 8px; border-radius: 6px; border: 1px solid var(--divider-color, #e0e0e0); background: var(--card-background-color); color: var(--primary-text-color); }
        .days { display: flex; gap: 6px; flex-wrap: wrap; }
        button { font: inherit; font-size: 14px; padding: 6px 12px; border-radius: 6px; border: 1px solid var(--divider-color, #e0e0e0); background: transparent; color: var(--primary-text-color); cursor: pointer; }
        .day { padding: 4px 10px; font-size: 13px; }
        .day.on { background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); border-color: var(--primary-color, #03a9f4); }
        .primary { background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); border-color: var(--primary-color, #03a9f4); }
        .danger { color: var(--error-color, #db4437); border-color: var(--error-color, #db4437); }
        .warn .danger { background: var(--error-color, #db4437); color: #fff; }
        .row-end { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
        .left { margin-right: auto; }
        .warn { border: 1px solid var(--error-color, #db4437); color: var(--error-color, #db4437); border-radius: 8px; padding: 10px; font-size: 13px; }
        .error { color: var(--error-color, #db4437); font-size: 13px; margin: 6px 0; }
        .error.small { font-size: 12px; margin: 2px 0 0; }
        .add { width: 100%; margin-top: 8px; }
        .master { display: flex; flex-direction: row; justify-content: space-between; align-items: center; gap: 12px; padding: 4px 0 10px; font-size: 14px; font-weight: 500; color: var(--primary-text-color); cursor: pointer; }
        .paused { background: var(--secondary-background-color, #eee); border-radius: 8px; padding: 8px 10px; font-size: 13px; margin-bottom: 8px; }
      </style>
      <ha-card>
        <div class="title"><h2>${title}</h2>${s ? `<span class="count">${s.timers.length} of ${s.max}</span>` : ""}</div>
        ${body}
      </ha-card>`;
  }
}

// Defined once the frontend exists, for the same reason as the dial card: a
// card served through add_extra_js_url races the bundle that installs the
// scoped element registry. See truma-climate-dial-card.js.
customElements.whenDefined("home-assistant").then(() => {
  if (!customElements.get("truma-timers-card")) {
    customElements.define("truma-timers-card", TrumaTimersCard);
  }
});

window.customCards = window.customCards || [];
window.customCards.push({
  type: "truma-timers-card",
  name: "Truma timers",
  description: "Up to ten heating and hot water timers for Truma Combi and Alde boilers, run by Home Assistant.",
  preview: false,
  documentationURL: "https://github.com/darenshaw/truma-inet-x-ha/blob/main/docs/card.md",
});
