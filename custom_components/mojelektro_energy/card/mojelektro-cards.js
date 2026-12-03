/*
 * Dashboard cards for Moj elektro.
 *
 * Plain web components (no build step, no libraries). Home Assistant gives
 * each card a `hass` object on every state change; the cards read the
 * sensors of the Moj elektro device. The cards only show facts; they give
 * no advice.
 *
 * 1. Time blocks: when is electricity expensive? Today's blocks as a bar,
 *    other days and the week (fetched from the integration over the
 *    websocket, so the tariff rules exist only in Python), and optional
 *    live power against the agreed power of the current block.
 *
 *      type: custom:mojelektro-time-block-card
 *      entity: sensor.moj_elektro_..._current_time_block
 *      power_entity: sensor.p1_meter_power   # optional
 *
 * 2. Peaks: when did I go over my agreed power? The highest 15-minute peaks
 *    per block, month by month. The latest month comes from a sensor
 *    attribute, older months and the 15-minute curve of a day from the
 *    integration's get_peaks and get_readings actions.
 *
 *      type: custom:mojelektro-peaks-card
 *      entity: sensor.moj_elektro_..._overshoots_this_month
 */

const DOMAIN = "mojelektro_energy";
// The tariff tables use Slovenian clock time, wherever the browser is.
const TARIFF_TZ = "Europe/Ljubljana";
const DAY_MS = 24 * 60 * 60 * 1000;
// From this share of agreed power on, a block counts as "close to the limit".
const NEAR_LIMIT = 0.9;

// Block 1 is the most expensive, block 5 the cheapest.
const BLOCK_COLORS = {
  1: { bg: "#e53935", fg: "#ffffff" },
  2: { bg: "#fb8c00", fg: "#ffffff" },
  3: { bg: "#fdd835", fg: "#212121" },
  4: { bg: "#9ccc65", fg: "#212121" },
  5: { bg: "#43a047", fg: "#ffffff" },
};

// Plural forms follow Intl.PluralRules: Slovenian has one/two/few/other.
const STRINGS = {
  en: {
    blocks_title: "Time blocks",
    peaks_title: "Peaks",
    block: "Block",
    until: "until",
    agreed_now: "Agreed power now",
    agreed: "Agreed power",
    agreed_short: "agreed",
    of_agreed: "of {agreed} agreed",
    today: "Today",
    tap_hint: "Tap a block on the bar for details.",
    previous: "Previous day",
    next: "Next day",
    previous_month: "Previous month",
    next_month: "Next month",
    latest: "Latest",
    over_total: {
      one: "Above agreed power in {n} quarter-hour interval",
      other: "Above agreed power in {n} quarter-hour intervals",
    },
    over_none: "Never above agreed power",
    agreed_value: "agreed {kw}",
    block_over: "{n}× above",
    block_none: "never above",
    estimated: "Estimated value, may still change",
    loading: "Loading…",
    load_error: "Could not load data: {error}",
    no_month_data: "No data for this month.",
    data_through: "Data up to {day}",
    peaks_hint: "Tap a peak to see its whole day.",
    logbook: "What happened then",
    bar_text: "{time} · {power} · block {block} · agreed {agreed}",
    bar_over: "{time} · {power} · block {block} · {over} above {agreed}",
    missing: "Pick a Moj elektro sensor in the card settings.",
  },
  sl: {
    blocks_title: "Časovni bloki",
    peaks_title: "Konice",
    block: "Blok",
    until: "do",
    agreed_now: "Dogovorjena moč zdaj",
    agreed: "Dogovorjena moč",
    agreed_short: "dogovorjena",
    of_agreed: "od {agreed} dogovorjene",
    today: "Danes",
    tap_hint: "Tapni blok na traku za podrobnosti.",
    previous: "Prejšnji dan",
    next: "Naslednji dan",
    previous_month: "Prejšnji mesec",
    next_month: "Naslednji mesec",
    latest: "Zadnji",
    over_total: {
      one: "Nad dogovorjeno močjo v {n} četrturnem intervalu",
      other: "Nad dogovorjeno močjo v {n} četrturnih intervalih",
    },
    over_none: "Nikoli nad dogovorjeno močjo",
    agreed_value: "dogovorjena {kw}",
    block_over: "{n}× nad",
    block_none: "nikoli nad",
    estimated: "Ocenjena vrednost, se lahko še spremeni",
    loading: "Nalagam …",
    load_error: "Podatkov ni bilo mogoče naložiti: {error}",
    no_month_data: "Za ta mesec ni podatkov.",
    data_through: "Podatki do {day}",
    peaks_hint: "Tapni konico za prikaz celega dne.",
    logbook: "Kaj se je takrat dogajalo",
    bar_text: "{time} · {power} · blok {block} · dogovorjena {agreed}",
    bar_over: "{time} · {power} · blok {block} · {over} nad {agreed}",
    missing: "V nastavitvah kartice izberi senzor Moj elektro.",
  },
};

const escapeHtml = (text) =>
  String(text).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

/** Minutes since local midnight for "HH:MM"; "00:00" as an end means 24:00. */
const toMinutes = (hhmm, isEnd = false) => {
  const [h, m] = hhmm.split(":").map(Number);
  const minutes = h * 60 + m;
  return isEnd && minutes === 0 ? 24 * 60 : minutes;
};

/** Today's date in Slovenia as "YYYY-MM-DD". */
const todayString = () => new Date().toLocaleDateString("en-CA", { timeZone: TARIFF_TZ });

/** Date strings are handled as UTC midnights, so adding days never hits DST. */
const addDays = (dateString, days) =>
  new Date(Date.parse(`${dateString}T00:00:00Z`) + days * DAY_MS).toISOString().slice(0, 10);

const mondayOf = (dateString) => {
  const weekday = (new Date(`${dateString}T00:00:00Z`).getUTCDay() + 6) % 7; // Monday = 0
  return addDays(dateString, -weekday);
};

/** Current wall-clock minutes in Slovenian time. */
const nowMinutes = () => {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TARIFF_TZ,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date());
  const get = (type) => Number(parts.find((p) => p.type === type).value);
  return get("hour") * 60 + get("minute");
};

/** Power in kW from a sensor in W, kW or MW. */
const toKw = (stateObj) => {
  const value = Number(stateObj?.state);
  if (!stateObj || stateObj.state === "" || Number.isNaN(value)) return undefined;
  const unit = stateObj.attributes.unit_of_measurement;
  if (unit === "W") return value / 1000;
  if (unit === "MW") return value * 1000;
  return value;
};

const isNumber = (value) => value !== undefined && value !== null && !Number.isNaN(Number(value));

/** Shared plumbing: config, hass updates, translations, sibling sensors. */
class MojElektroCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    // One listener per card; elements say what they do via data-action.
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = { ...config };
    this._renderKey = undefined;
    if (this._hass) this._render(true);
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  /** Default config for the card picker: the first sensor with this key. */
  static _stub(hass, translationKey) {
    const entry = Object.values(hass.entities || {}).find(
      (e) => e.platform === DOMAIN && e.translation_key === translationKey,
    );
    return { entity: entry ? entry.entity_id : "" };
  }

  /** Full locale for formatting dates and numbers, e.g. "en-GB". */
  _locale() {
    return this._hass?.locale?.language || this._hass?.language || "en";
  }

  /** Language for picking strings, e.g. "en". */
  _lang() {
    return this._locale().split("-")[0];
  }

  /** Translate a key and fill {placeholders}; n picks the plural form. */
  _t(key, values = {}) {
    let text = (STRINGS[this._lang()] || STRINGS.en)[key] ?? STRINGS.en[key];
    if (typeof text === "object") {
      const form = new Intl.PluralRules(this._locale()).select(values.n ?? 0);
      text = text[form] ?? text.other;
    }
    return text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
  }

  _kw(value, digits = 1) {
    return isNumber(value)
      ? `${Number(value).toLocaleString(this._locale(), { maximumFractionDigits: digits })} kW`
      : "–";
  }

  _pct(ratio) {
    return Number(ratio).toLocaleString(this._locale(), { style: "percent", maximumFractionDigits: 0 });
  }

  _formatDay(dateString, options) {
    // Date strings are UTC midnights, so format them in UTC.
    return new Date(`${dateString}T00:00:00Z`).toLocaleDateString(this._locale(), {
      timeZone: "UTC",
      ...options,
    });
  }

  _formatMoment(iso, options) {
    return new Date(iso).toLocaleString(this._locale(), { timeZone: TARIFF_TZ, hourCycle: "h23", ...options });
  }

  /** Other sensors of the same device, found by their translation key. */
  _siblings(translationKey) {
    const entities = this._hass.entities || {};
    // The registry object only changes when entities are added or renamed,
    // so cache the lookups instead of scanning all entities on every update.
    if (this._siblingsFor !== entities || this._siblingsEntity !== this._config.entity) {
      this._siblingsFor = entities;
      this._siblingsEntity = this._config.entity;
      this._siblingCache = {};
    }
    if (!(translationKey in this._siblingCache)) {
      const own = entities[this._config.entity];
      this._siblingCache[translationKey] = own
        ? Object.values(entities)
            .filter((e) => e.device_id === own.device_id && e.translation_key === translationKey)
            .map((e) => e.entity_id)
        : [];
    }
    return this._siblingCache[translationKey];
  }

  _sibling(translationKey) {
    const entityId = this._siblings(translationKey)[0];
    return entityId ? this._hass.states[entityId] : undefined;
  }

  /** One of five per-block sensors sharing a translation key, e.g. "..._block_3". */
  _blockEntity(translationKey, block) {
    return this._siblings(translationKey).find((id) => id.endsWith(`_${block}`));
  }

  _moreInfo(entityId) {
    if (!entityId) return;
    // Home Assistant opens its more-info dialog for this event.
    this.dispatchEvent(
      new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }),
    );
  }

  _onClick(ev) {
    const target = ev.target.closest("[data-action]");
    if (target?.dataset.action === "more-info") this._moreInfo(target.dataset.entity);
    return target;
  }

  /** Redraw only when one of the given states changed (or when forced). */
  _changed(states, force) {
    const key = states.map((s) => s?.last_updated).join("|");
    if (!force && key === this._renderKey) return false;
    this._renderKey = key;
    return true;
  }

  _showMissing() {
    this.shadowRoot.innerHTML = `${BASE_STYLE}<ha-card><div class="missing">${escapeHtml(
      this._t("missing"),
    )}</div></ha-card>`;
  }
}

/* ------------------------------------------------------------------ */
/* 1. Time blocks                                                     */
/* ------------------------------------------------------------------ */

class MojElektroTimeBlockCard extends MojElektroCard {
  constructor() {
    super();
    this._viewDate = null; // null = follow today
    this._weeks = {}; // Monday "YYYY-MM-DD" -> days from the websocket, or "loading"
    this._detail = null; // text shown under the bar after a tap/hover
    this.shadowRoot.addEventListener("pointerover", (ev) => {
      const segment = ev.target.closest("[data-action='segment']");
      if (segment) this._showDetail(segment);
    });
  }

  static getStubConfig(hass) {
    return MojElektroCard._stub(hass, "time_block");
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { integration: DOMAIN, domain: "sensor" } } },
        },
        {
          name: "power_entity",
          selector: { entity: { filter: { domain: "sensor", device_class: "power" } } },
        },
        { name: "title", selector: { text: {} } },
      ],
    };
  }

  getCardSize() {
    return 6;
  }

  connectedCallback() {
    // Move the "now" marker once a minute even if no state changes.
    this._timer = setInterval(() => this._render(true), 60 * 1000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  _onClick(ev) {
    const target = super._onClick(ev);
    if (!target) return;
    const { action } = target.dataset;
    if (action === "segment") this._showDetail(target);
    if (!["day", "today", "shift"].includes(action)) return;
    if (action === "day") this._viewDate = target.dataset.date;
    if (action === "today") this._viewDate = null;
    if (action === "shift") this._viewDate = addDays(this._shownDate(), Number(target.dataset.days));
    this._detail = null;
    this._render(true);
  }

  _showDetail(segment) {
    const { start, end, block } = segment.dataset;
    const agreed = this._sibling("current_agreed_power")?.attributes?.agreed_power_by_block?.[block];
    this._detail = `${start}–${end} · ${this._t("block")} ${block} · ${this._t("agreed_short")} ${this._kw(agreed)}`;
    const el = this.shadowRoot.querySelector(".detail");
    if (el) {
      el.textContent = this._detail;
      el.classList.remove("hint");
    }
  }

  _shownDate() {
    return this._viewDate || todayString();
  }

  /** Load a week's schedule from the integration once, then redraw. */
  _ensureWeek(monday) {
    if (this._weeks[monday] || !this._hass.callWS) return;
    this._weeks[monday] = "loading";
    this._hass
      .callWS({ type: `${DOMAIN}/schedule`, start_date: monday, days: 7 })
      .then((result) => {
        this._weeks[monday] = result.days;
        this._render(true);
      })
      .catch((err) => {
        console.error("Moj elektro card: could not load schedule", err);
        delete this._weeks[monday];
      });
  }

  _render(force = false) {
    if (!this._config || !this._hass) return;
    const blockState = this._hass.states[this._config.entity];
    const change = blockState && this._sibling("next_time_block_change");
    const power = blockState && this._sibling("current_agreed_power");
    const live = this._config.power_entity ? this._hass.states[this._config.power_entity] : undefined;
    if (!this._changed([blockState, change, power, live], force)) return;

    if (!blockState?.attributes?.schedule_today) {
      this._showMissing();
      return;
    }

    const today = todayString();
    const shown = this._shownDate();
    const isToday = shown === today;
    const monday = mondayOf(shown);
    this._ensureWeek(monday);
    const week = Array.isArray(this._weeks[monday]) ? this._weeks[monday] : null;

    // Until the websocket answers, today's schedule comes from the sensor.
    const shownDay =
      week?.find((d) => d.date === shown) ||
      (isToday
        ? {
            date: today,
            season: blockState.attributes.season,
            day_type: blockState.attributes.day_type,
            periods: blockState.attributes.schedule_today,
          }
        : null);

    const block = Number(blockState.state);
    const agreedByBlock = power?.attributes?.agreed_power_by_block || {};
    const fmtAttr = (attr, value) =>
      this._hass.formatEntityAttributeValue
        ? this._hass.formatEntityAttributeValue(blockState, attr, value)
        : value;
    const blockName = (b) => `${this._t("block")} ${b}`;
    const color = BLOCK_COLORS[block] || { bg: "var(--disabled-color)", fg: "#fff" };

    const next = change
      ? `${this._t("until")} ${this._formatMoment(change.state, {
          hour: "2-digit",
          minute: "2-digit",
          ...(change.state.slice(0, 10) <= today ? {} : { weekday: "short" }),
        })} → ${blockName(change.attributes.next_block)}`
      : "";
    const dayLabel = isToday
      ? this._t("today")
      : this._formatDay(shown, { weekday: "short", day: "numeric", month: "short" });

    const usedBlocks = new Set((shownDay?.periods || []).map((p) => p.block));
    const legend = [1, 2, 3, 4, 5]
      .map((b) => {
        const c = BLOCK_COLORS[b];
        const classes = ["chip", isToday && b === block ? "current" : "", usedBlocks.has(b) ? "" : "unused"];
        const entity = this._blockEntity("agreed_power_block", b) || power?.entity_id || "";
        return `<button class="${classes.join(" ")}" data-action="more-info" data-entity="${escapeHtml(entity)}">
          <span class="dot" style="background:${c.bg};color:${c.fg}">${b}</span>
          <span>${escapeHtml(this._kw(agreedByBlock[b]))}</span>
        </button>`;
      })
      .join("");

    const weekRows = (week || [])
      .map(
        (d) => `<button class="week-row${d.date === shown ? " selected" : ""}${
          d.date === today ? " is-today" : ""
        }" data-action="day" data-date="${d.date}">
          <span class="week-label">${escapeHtml(this._formatDay(d.date, { weekday: "short", day: "numeric" }))}</span>
          <span class="mini-bar">${this._segments(d.periods, false)}</span>
        </button>`,
      )
      .join("");

    const title = this._config.title ?? this._t("blocks_title");
    this.shadowRoot.innerHTML = `${BASE_STYLE}${BLOCKS_STYLE}
      <ha-card>
        <div class="header">
          <span class="title">${escapeHtml(title)}</span>
          <span class="meta">${
            shownDay
              ? `${escapeHtml(fmtAttr("season", shownDay.season))} · ${escapeHtml(
                  fmtAttr("day_type", shownDay.day_type),
                )}`
              : ""
          }</span>
        </div>

        <div class="now">
          <button class="badge" style="background:${color.bg};color:${color.fg}"
            data-action="more-info" data-entity="${escapeHtml(this._config.entity)}">${block}</button>
          <div class="info">
            <div class="primary">${escapeHtml(blockName(block))}</div>
            <div class="secondary">${escapeHtml(next)}</div>
          </div>
          ${this._powerBox(power, live)}
        </div>

        <div class="nav">
          <button class="icon" data-action="shift" data-days="-1" aria-label="${escapeHtml(this._t("previous"))}">‹</button>
          <span class="day-label">${escapeHtml(dayLabel)}</span>
          <button class="icon" data-action="shift" data-days="1" aria-label="${escapeHtml(this._t("next"))}">›</button>
          ${isToday ? "" : `<button class="pill" data-action="today">${escapeHtml(this._t("today"))}</button>`}
        </div>

        <div class="bar">
          ${shownDay ? this._segments(shownDay.periods, true, isToday ? block : null) : ""}
          ${isToday ? `<div class="marker" style="left:${(nowMinutes() / 1440) * 100}%"></div>` : ""}
        </div>
        <div class="ticks"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
        <div class="detail${this._detail ? "" : " hint"}">${escapeHtml(this._detail || this._t("tap_hint"))}</div>

        <div class="week">${weekRows}</div>

        <div class="section-title">${escapeHtml(this._t("agreed"))}</div>
        <div class="legend">${legend}</div>
      </ha-card>`;
  }

  /** Agreed power now, or live power against it when a power sensor is set. */
  _powerBox(power, live) {
    const agreed = Number(power?.state);
    const kw = toKw(live);
    if (kw === undefined || !agreed) {
      return `<button class="power" data-action="more-info" data-entity="${escapeHtml(power?.entity_id || "")}">
          <div class="primary">${escapeHtml(this._kw(power?.state))}</div>
          <div class="secondary">${escapeHtml(this._t("agreed_now"))}</div>
        </button>`;
    }
    const ratio = kw / agreed;
    const level = ratio >= 1 ? "over" : ratio >= NEAR_LIMIT ? "near" : "ok";
    return `<button class="power" data-action="more-info" data-entity="${escapeHtml(this._config.power_entity)}">
        <div class="primary ${level === "ok" ? "" : `pct ${level}`}">${escapeHtml(this._kw(kw, 2))}</div>
        <div class="secondary">${escapeHtml(this._t("of_agreed", { agreed: this._kw(agreed) }))}</div>
        <span class="track"><span class="fill ${level}" style="width:${Math.min(100, ratio * 100)}%"></span></span>
      </button>`;
  }

  /** Colored bar segments for one day's periods. */
  _segments(periods, interactive, currentBlock = null) {
    return periods
      .map((p) => {
        const start = toMinutes(p.start);
        const end = toMinutes(p.end, true);
        const width = ((end - start) / 1440) * 100;
        const c = BLOCK_COLORS[p.block];
        const dim = currentBlock !== null && p.block !== currentBlock ? " dim" : "";
        const label = interactive && width >= 4 ? p.block : "";
        const data = interactive
          ? `data-action="segment" data-start="${p.start}" data-end="${p.end}" data-block="${p.block}"`
          : "";
        return `<div class="segment${dim}" ${data}
          style="left:${(start / 1440) * 100}%;width:${width}%;background:${c.bg};color:${c.fg}">${label}</div>`;
      })
      .join("");
  }
}

/* ------------------------------------------------------------------ */
/* 2. Peaks                                                           */
/* ------------------------------------------------------------------ */

// Moj elektro keeps two years of data, so the oldest whole month is 23 back.
const MAX_MONTHS_BACK = 23;
// The sensor attribute holds five peaks per block.
const MAX_PEAKS = 5;
const DEFAULT_PEAKS = 3;
const INTERVAL_MS = 15 * 60 * 1000;

/** "YYYY-MM" plus n months. */
const addMonths = (month, n) => {
  const [year, m] = month.split("-").map(Number);
  return new Date(Date.UTC(year, m - 1 + n, 1)).toISOString().slice(0, 7);
};

/** Last day of a "YYYY-MM" month as "YYYY-MM-DD". */
const lastDayOf = (month) => {
  const [year, m] = month.split("-").map(Number);
  return new Date(Date.UTC(year, m, 0)).toISOString().slice(0, 10);
};

class MojElektroPeaksCard extends MojElektroCard {
  constructor() {
    super();
    this._month = null; // null = follow the month of the latest data
    this._selected = null; // start (ISO) of the tapped peak
    this._clearCache();
    this.shadowRoot.addEventListener("pointerover", (ev) => {
      const bar = ev.target.closest("[data-action='bar']");
      if (bar) this._showBar(Number(bar.dataset.index));
    });
  }

  static getStubConfig(hass) {
    return MojElektroCard._stub(hass, "month_overshoots");
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { integration: DOMAIN, domain: "sensor" } } },
        },
        { name: "peaks", selector: { number: { min: 1, max: MAX_PEAKS, mode: "box" } } },
        { name: "title", selector: { text: {} } },
      ],
    };
  }

  setConfig(config) {
    // Older months were loaded with the old number of peaks.
    this._clearCache();
    super.setConfig(config);
  }

  getCardSize() {
    return 6;
  }

  _clearCache() {
    this._months = {}; // "YYYY-MM" -> get_peaks response, "loading" or { error }
    this._days = {}; // "YYYY-MM-DD" -> get_readings response, "loading" or { error }
  }

  _peakCount() {
    const n = Math.round(Number(this._config.peaks ?? DEFAULT_PEAKS));
    return Number.isFinite(n) ? Math.min(MAX_PEAKS, Math.max(1, n)) : DEFAULT_PEAKS;
  }

  _onClick(ev) {
    const target = super._onClick(ev);
    if (!target) return;
    const { action } = target.dataset;
    if (action === "bar") return this._showBar(Number(target.dataset.index));
    if (action === "logbook") return this._openLogbook(target.dataset.start);
    if (action === "shift") this._month = addMonths(this._shownMonth(), Number(target.dataset.months));
    else if (action === "latest") this._month = null;
    else if (action === "peak") {
      this._selected = this._selected === target.dataset.start ? null : target.dataset.start;
      return this._render(true);
    } else return;
    this._selected = null;
    this._forgetErrors();
    this._render(true);
  }

  /** Let a failed month or day load again when the user comes back to it. */
  _forgetErrors() {
    for (const store of [this._months, this._days]) {
      for (const key of Object.keys(store)) if (store[key]?.error) delete store[key];
    }
  }

  _latestMonth() {
    return this._hass.states[this._config.entity]?.attributes?.month;
  }

  _shownMonth() {
    return this._month || this._latestMonth();
  }

  /** The config entry of the card's device, so the action picks the right usage point. */
  _configEntryId() {
    const entity = this._hass.entities?.[this._config.entity];
    return this._hass.devices?.[entity?.device_id]?.config_entries?.[0];
  }

  /** Call one of the integration's actions once per key and redraw when it answers. */
  _load(store, key, service, data) {
    if (store[key] || !this._hass.callWS) return;
    store[key] = "loading";
    const entryId = this._configEntryId();
    this._hass
      .callWS({
        type: "call_service",
        domain: DOMAIN,
        service,
        service_data: { ...data, ...(entryId ? { config_entry_id: entryId } : {}) },
        return_response: true,
      })
      .then((result) => {
        store[key] = result.response;
      })
      .catch((err) => {
        store[key] = { error: err?.message || String(err) };
      })
      .finally(() => this._render(true));
  }

  _render(force = false) {
    if (!this._config || !this._hass) return;
    const anchor = this._hass.states[this._config.entity];
    const until = anchor && this._sibling("data_until");
    if (!this._changed([anchor, until], force)) return;

    const latest = anchor?.attributes?.month;
    if (!latest) {
      this._showMissing();
      return;
    }
    if (this._month === latest) this._month = null;
    const month = this._shownMonth();
    const isLatest = month === latest;

    let data;
    if (isLatest) {
      // The current month is in the sensor: no API call needed.
      data = Array.isArray(anchor.attributes.blocks) ? { blocks: anchor.attributes.blocks } : null;
    } else {
      this._load(this._months, month, "get_peaks", {
        start_date: `${month}-01`,
        end_date: lastDayOf(month),
        limit: this._peakCount(),
      });
      data = this._months[month];
    }

    const monthName = this._formatDay(`${month}-01`, { month: "long", year: "numeric" });
    const earliest = addMonths(latest, -MAX_MONTHS_BACK);
    const footer = [
      isLatest && until && !Number.isNaN(Date.parse(until.state))
        ? this._t("data_through", {
            day: this._formatMoment(new Date(Date.parse(until.state) - 60 * 1000).toISOString(), {
              weekday: "short",
              day: "numeric",
              month: "numeric",
            }),
          })
        : "",
      data?.blocks?.length ? this._t("peaks_hint") : "",
    ].filter(Boolean);

    const title = this._config.title ?? this._t("peaks_title");
    this.shadowRoot.innerHTML = `${BASE_STYLE}${PEAKS_STYLE}
      <ha-card>
        <div class="header"><span class="title">${escapeHtml(title)}</span></div>
        <div class="nav">
          <button class="icon" data-action="shift" data-months="-1" ${month <= earliest ? "disabled" : ""}
            aria-label="${escapeHtml(this._t("previous_month"))}">‹</button>
          <span class="day-label">${escapeHtml(monthName.charAt(0).toUpperCase() + monthName.slice(1))}</span>
          <button class="icon" data-action="shift" data-months="1" ${isLatest ? "disabled" : ""}
            aria-label="${escapeHtml(this._t("next_month"))}">›</button>
          ${isLatest ? "" : `<button class="pill" data-action="latest">${escapeHtml(this._t("latest"))}</button>`}
        </div>
        ${this._body(data)}
        ${footer.length ? `<div class="footer secondary">${escapeHtml(footer.join(" · "))}</div>` : ""}
      </ha-card>`;
  }

  _body(data) {
    if (data === "loading" || data === undefined) return this._message(this._t("loading"));
    if (data?.error) return this._message(this._t("load_error", { error: data.error }), "error");
    if (!data?.blocks?.length) return this._message(this._t("no_month_data"));
    const total = data.blocks.reduce((sum, b) => sum + (b.overshoot_intervals || 0), 0);
    const summary = total ? this._t("over_total", { n: total }) : this._t("over_none");
    return `<div class="summary ${total ? "over" : ""}">${escapeHtml(summary)}</div>
      ${data.blocks.map((b) => this._blockSection(b)).join("")}`;
  }

  _message(text, kind = "") {
    return `<div class="message ${kind}">${escapeHtml(text)}</div>`;
  }

  /** One block: its agreed power, how many intervals were above it, the top peaks. */
  _blockSection(b) {
    const c = BLOCK_COLORS[b.block] || { bg: "var(--disabled-color)", fg: "#fff" };
    const peaks = (b.peaks || []).slice(0, this._peakCount());
    const agreed = peaks.find((p) => isNumber(p.agreed_power_kw))?.agreed_power_kw;
    const count = b.overshoot_intervals || 0;
    return `<div class="block">
        <div class="block-head">
          <span class="dot" style="background:${c.bg};color:${c.fg}">${b.block}</span>
          <span class="block-name">${escapeHtml(`${this._t("block")} ${b.block}`)}</span>
          <span class="secondary">${isNumber(agreed) ? escapeHtml(this._t("agreed_value", { kw: this._kw(agreed) })) : ""}</span>
          <span class="count ${count ? "over" : ""}">${escapeHtml(
            count ? this._t("block_over", { n: count }) : this._t("block_none"),
          )}</span>
        </div>
        <div class="peaks">${peaks
          .map((p) => this._peakRow(p) + (p.start === this._selected ? this._dayPanel(p) : ""))
          .join("")}</div>
      </div>`;
  }

  _peakRow(p) {
    const when = this._formatMoment(p.start, {
      weekday: "short",
      day: "numeric",
      month: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
    const over = Number(p.over_kw) > 0;
    const share = isNumber(p.agreed_power_kw) && p.agreed_power_kw > 0 ? this._pct(p.power_kw / p.agreed_power_kw) : "";
    const selected = p.start === this._selected;
    return `<button class="peak${selected ? " selected" : ""}" data-action="peak"
        data-start="${escapeHtml(p.start)}" aria-expanded="${selected}">
        <span class="when">${escapeHtml(when)}</span>
        <span class="value"${p.estimated ? ` title="${escapeHtml(this._t("estimated"))}"` : ""}>${
          p.estimated ? "≈ " : ""
        }${escapeHtml(this._kw(p.power_kw, 2))}</span>
        <span class="delta ${over ? "over" : ""}">${escapeHtml(over ? `+${this._kw(p.over_kw, 2)}` : share)}</span>
      </button>`;
  }

  /** The whole day of a peak: 15-minute power against agreed power. */
  _dayPanel(peak) {
    const day = peak.start.slice(0, 10); // the ISO string is in Slovenian time
    this._load(this._days, day, "get_readings", { start_date: day });
    const result = this._days[day];
    const title = this._formatDay(day, { weekday: "long", day: "numeric", month: "long" });

    let content;
    if (result === "loading" || result === undefined) content = this._message(this._t("loading"));
    else if (result.error) content = this._message(this._t("load_error", { error: result.error }), "error");
    else {
      this._dayRows = result.readings || [];
      const index = this._dayRows.findIndex((r) => r.start === peak.start);
      content = `${this._dayChart(this._dayRows, index)}
        <div class="ticks"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
        <div class="bar-detail">${escapeHtml(this._barText(this._dayRows[index]))}</div>`;
    }
    return `<div class="day-panel">
        <div class="day-head">
          <span class="day-title">${escapeHtml(title.charAt(0).toUpperCase() + title.slice(1))}</span>
          <button class="link" data-action="logbook" data-start="${escapeHtml(peak.start)}">${escapeHtml(
            this._t("logbook"),
          )} ›</button>
        </div>
        ${content}
      </div>`;
  }

  /** One column per interval, colored by block, with the agreed power as a line. */
  _dayChart(rows, selectedIndex) {
    const top = Math.max(0.1, ...rows.map((r) => Math.max(Number(r.power_kw) || 0, Number(r.agreed_power_kw) || 0))) * 1.1;
    const width = 100 / Math.max(rows.length, 1);
    const columns = rows
      .map((r, i) => {
        const c = BLOCK_COLORS[r.block] || { bg: "var(--disabled-color)" };
        const height = ((Number(r.power_kw) || 0) / top) * 100;
        const agreed = isNumber(r.agreed_power_kw)
          ? `<div class="agreed-line" style="bottom:${(r.agreed_power_kw / top) * 100}%"></div>`
          : "";
        return `<div class="col${i === selectedIndex ? " selected" : ""}" data-action="bar" data-index="${i}"
            style="left:${i * width}%;width:${width}%">
            <div class="bar-fill" style="height:${height}%;background:${c.bg}"></div>${agreed}
          </div>`;
      })
      .join("");
    return `<div class="chart">${columns}</div>`;
  }

  _barText(r) {
    if (!r) return "";
    const time = (iso) => this._formatMoment(iso, { hour: "2-digit", minute: "2-digit" });
    const end = new Date(Date.parse(r.start) + INTERVAL_MS).toISOString();
    return this._t(Number(r.over_kw) > 0 ? "bar_over" : "bar_text", {
      time: `${time(r.start)}–${time(end)}`,
      power: this._kw(r.power_kw, 2),
      block: r.block,
      agreed: this._kw(r.agreed_power_kw),
      over: this._kw(r.over_kw, 2),
    });
  }

  /** Show an interval's values under the chart without redrawing the card. */
  _showBar(index) {
    const el = this.shadowRoot.querySelector(".bar-detail");
    if (el && this._dayRows?.[index]) el.textContent = this._barText(this._dayRows[index]);
  }

  /** Open HA's logbook around the peak: what was switched on or off then. */
  _openLogbook(startIso) {
    const start = Date.parse(startIso);
    const params = new URLSearchParams({
      start_date: new Date(start - 60 * 60 * 1000).toISOString(),
      end_date: new Date(start + INTERVAL_MS + 60 * 60 * 1000).toISOString(),
    });
    // How Home Assistant's own frontend navigates without reloading the page.
    window.history.pushState(null, "", `/logbook?${params}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }
}

/* ------------------------------------------------------------------ */
/* Styles                                                             */
/* ------------------------------------------------------------------ */

const BASE_STYLE = `<style>
  ha-card { padding: 16px; }
  button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer;
           text-align: inherit; }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 6px; }
  .missing { color: var(--secondary-text-color); }
  .header { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .title { font-size: 1.1em; font-weight: 500; color: var(--primary-text-color); }
  .meta, .secondary, .ticks, .section-title { color: var(--secondary-text-color); font-size: 0.85em; }
  .primary { font-size: 1.05em; font-weight: 500; color: var(--primary-text-color); }
  .dot { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center;
         font-size: 0.8em; font-weight: 600; flex: none; }
  .nav { display: flex; align-items: center; gap: 4px; margin: 8px 0 6px; }
  .nav .icon { width: 28px; height: 28px; border-radius: 50%; font-size: 1.3em; line-height: 1;
               display: grid; place-items: center; }
  .nav .icon:hover:not(:disabled), .pill:hover { background: var(--secondary-background-color); }
  .nav .icon:disabled { opacity: 0.3; cursor: default; }
  .day-label { min-width: 90px; text-align: center; font-weight: 500; color: var(--primary-text-color); }
  .pill { margin-left: auto; padding: 2px 10px; border-radius: 12px; font-size: 0.85em;
          border: 1px solid var(--divider-color); }
  .ticks { display: flex; justify-content: space-between; margin-top: 4px; }
  .track { display: block; height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
  .fill { display: block; height: 100%; border-radius: 3px; }
  .fill.ok { background: var(--success-color, #43a047); }
  .fill.near { background: var(--warning-color, #fb8c00); }
  .fill.over { background: var(--error-color, #e53935); }
  .pct.near { color: var(--warning-color, #fb8c00); font-weight: 600; }
  .pct.over { color: var(--error-color, #e53935); font-weight: 600; }
</style>`;

const BLOCKS_STYLE = `<style>
  .now { display: flex; align-items: center; gap: 12px; margin: 14px 0; }
  .badge { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center;
           font-size: 1.5em; font-weight: 600; flex: none; text-align: center; }
  .info { flex: 1; min-width: 0; }
  .power { text-align: right; }
  .power .track { width: 88px; margin: 4px 0 0 auto; }
  .bar { position: relative; height: 30px; border-radius: 8px; overflow: hidden; background: var(--divider-color); }
  .segment { position: absolute; top: 0; bottom: 0; display: grid; place-items: center;
             font-size: 0.8em; font-weight: 600; box-shadow: inset -1px 0 0 rgba(0, 0, 0, 0.15); }
  .bar .segment { cursor: pointer; }
  .bar .segment:hover { filter: brightness(1.1); }
  .segment.dim { opacity: 0.55; }
  .marker { position: absolute; top: -2px; bottom: -2px; width: 3px; margin-left: -1.5px;
            background: var(--primary-text-color); border-radius: 2px; pointer-events: none; }
  .detail { margin-top: 6px; min-height: 1.3em; font-size: 0.85em; color: var(--primary-text-color); }
  .detail.hint { color: var(--secondary-text-color); }
  .week { display: grid; gap: 4px; margin-top: 12px; }
  .week-row { display: flex; align-items: center; gap: 8px; padding: 2px 4px; border-radius: 6px; }
  .week-row:hover, .week-row.selected { background: var(--secondary-background-color); }
  .week-label { width: 56px; flex: none; font-size: 0.8em; color: var(--secondary-text-color); }
  .week-row.is-today .week-label { color: var(--primary-text-color); font-weight: 600; }
  .mini-bar { position: relative; flex: 1; height: 10px; border-radius: 3px; overflow: hidden; }
  .section-title { margin-top: 12px; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .chip { display: flex; align-items: center; gap: 6px; padding: 3px 10px 3px 3px; border-radius: 16px;
          border: 1px solid var(--divider-color); color: var(--primary-text-color); font-size: 0.9em; }
  .chip:hover { background: var(--secondary-background-color); }
  .chip.current { border-color: var(--primary-text-color); font-weight: 600; }
  .chip.unused { opacity: 0.5; }
</style>`;

const PEAKS_STYLE = `<style>
  .summary { margin: 6px 0 4px; font-weight: 500; color: var(--primary-text-color); }
  .summary.over { color: var(--error-color, #e53935); }
  .message { margin: 12px 0; color: var(--secondary-text-color); }
  .message.error { color: var(--error-color, #e53935); }
  .block { margin-top: 12px; }
  .block-head { display: flex; align-items: center; gap: 8px; }
  .block-name { font-weight: 500; color: var(--primary-text-color); }
  .count { margin-left: auto; font-size: 0.85em; color: var(--secondary-text-color); white-space: nowrap; }
  .count.over { color: var(--error-color, #e53935); font-weight: 600; }
  .peaks { display: grid; gap: 2px; margin: 4px 0 0 30px; }
  .peak { display: grid; grid-template-columns: 1fr auto 76px; gap: 8px; align-items: baseline; width: 100%;
          padding: 4px 6px; border-radius: 6px; font-size: 0.9em; color: var(--primary-text-color); }
  .peak:hover, .peak.selected { background: var(--secondary-background-color); }
  .when { color: var(--secondary-text-color); }
  .value, .delta { font-variant-numeric: tabular-nums; }
  .delta { text-align: right; color: var(--secondary-text-color); }
  .delta.over { color: var(--error-color, #e53935); font-weight: 600; }
  .day-panel { margin: 4px 0 8px; padding: 10px; border-radius: 8px; border: 1px solid var(--divider-color); }
  .day-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px;
              flex-wrap: wrap; margin-bottom: 8px; }
  .day-title { font-weight: 500; color: var(--primary-text-color); }
  .link { color: var(--primary-color); font-size: 0.85em; }
  .chart { position: relative; height: 96px; border-bottom: 1px solid var(--divider-color); }
  .col { position: absolute; top: 0; bottom: 0; cursor: pointer; }
  .bar-fill { position: absolute; bottom: 0; left: 0; right: 1px; opacity: 0.5; border-radius: 1px 1px 0 0; }
  .col:hover .bar-fill, .col.selected .bar-fill { opacity: 1; }
  .col.selected .bar-fill { box-shadow: 0 0 0 1px var(--primary-text-color); }
  .agreed-line { position: absolute; left: 0; right: 0; height: 2px; margin-bottom: -1px;
                 background: var(--primary-text-color); opacity: 0.55; pointer-events: none; }
  .bar-detail { margin-top: 6px; min-height: 1.3em; font-size: 0.85em; color: var(--primary-text-color); }
  .footer { display: block; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--divider-color); }
</style>`;

/* ------------------------------------------------------------------ */

const CARDS = [
  {
    type: "mojelektro-time-block-card",
    element: MojElektroTimeBlockCard,
    name: "Moj elektro time blocks",
    description: "When electricity is expensive: today's time blocks, other days and the week.",
  },
  {
    type: "mojelektro-peaks-card",
    element: MojElektroPeaksCard,
    name: "Moj elektro peaks",
    description: "When you went above your agreed power: the highest 15-minute peaks per time block, month by month.",
  },
];

window.customCards = window.customCards || [];
for (const card of CARDS) {
  if (customElements.get(card.type)) continue;
  customElements.define(card.type, card.element);
  // Makes the card show up in the dashboard's "Add card" dialog.
  window.customCards.push({
    type: card.type,
    name: card.name,
    description: card.description,
    preview: true,
    documentationURL: "https://github.com/mluksic/ha-mojelektro",
  });
}
