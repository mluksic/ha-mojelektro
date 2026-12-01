/*
 * Moj elektro time block card.
 *
 * A plain web component (no build step, no libraries). Home Assistant gives
 * the card a `hass` object on every state change. The card reads the sensors
 * of the Moj elektro device and asks the integration for the schedule of
 * other days over the websocket ("mojelektro_energy/schedule"), so the tariff
 * rules exist only in Python.
 *
 * Config:
 *   type: custom:mojelektro-time-block-card
 *   entity: sensor.moj_elektro_..._current_time_block   # required
 *   power_entity: sensor.p1_meter_power                 # optional, live power
 *   title: Time blocks                                  # optional
 */

const CARD_TYPE = "mojelektro-time-block-card";
const DOMAIN = "mojelektro_energy";
// The tariff tables use Slovenian clock time, wherever the browser is.
const TARIFF_TZ = "Europe/Ljubljana";
const DAY_MS = 24 * 60 * 60 * 1000;

// Block 1 is the most expensive, block 5 the cheapest.
const BLOCK_COLORS = {
  1: { bg: "#e53935", fg: "#ffffff" },
  2: { bg: "#fb8c00", fg: "#ffffff" },
  3: { bg: "#fdd835", fg: "#212121" },
  4: { bg: "#9ccc65", fg: "#212121" },
  5: { bg: "#43a047", fg: "#ffffff" },
};

const STRINGS = {
  en: {
    title: "Time blocks",
    block: "Block",
    until: "until",
    agreed_now: "Agreed power now",
    agreed: "Agreed power",
    agreed_short: "agreed",
    today: "Today",
    power_now: "Power now",
    of: "of",
    over_by: "Over by",
    tap_hint: "Tap a block on the bar for details.",
    previous: "Previous day",
    next: "Next day",
    missing: "Pick the Moj elektro “Current time block” sensor in the card settings.",
  },
  sl: {
    title: "Časovni bloki",
    block: "Blok",
    until: "do",
    agreed_now: "Dogovorjena moč zdaj",
    agreed: "Dogovorjena moč",
    agreed_short: "dogovorjena",
    today: "Danes",
    power_now: "Moč zdaj",
    of: "od",
    over_by: "Presežek",
    tap_hint: "Tapni blok na traku za podrobnosti.",
    previous: "Prejšnji dan",
    next: "Naslednji dan",
    missing: "V nastavitvah kartice izberi senzor Moj elektro »Trenutni časovni blok«.",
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
  if (!stateObj || Number.isNaN(value)) return undefined;
  const unit = stateObj.attributes.unit_of_measurement;
  if (unit === "W") return value / 1000;
  if (unit === "MW") return value * 1000;
  return value;
};

class MojElektroTimeBlockCard extends HTMLElement {
  constructor() {
    super();
    this._viewDate = null; // null = follow today
    this._weeks = {}; // Monday "YYYY-MM-DD" -> days from the websocket, or "loading"
    this._detail = null; // text shown under the bar after a tap/hover
    this.attachShadow({ mode: "open" });
    // One listener for the whole card; elements say what they do via data-action.
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
    this.shadowRoot.addEventListener("pointerover", (ev) => this._onHover(ev));
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = { ...config };
    this._renderKey = undefined;
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  connectedCallback() {
    // Move the "now" marker once a minute even if no state changes.
    this._timer = setInterval(() => this._render(true), 60 * 1000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  // Shown when the card is added from the card picker.
  static getStubConfig(hass) {
    const entry = Object.values(hass.entities || {}).find(
      (e) => e.platform === DOMAIN && e.translation_key === "time_block",
    );
    return { entity: entry ? entry.entity_id : "" };
  }

  // Lets the dashboard editor show a form instead of YAML.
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
    return 7;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _t(key) {
    return (STRINGS[this._lang()] || STRINGS.en)[key];
  }

  _lang() {
    return (this._hass?.locale?.language || this._hass?.language || "en").split("-")[0];
  }

  /** Find other sensors of the same device by their translation key. */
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

  /** The "Agreed power block N" sensor; all five share one translation key. */
  _agreedPowerEntity(block) {
    const ids = this._siblings("agreed_power_block");
    return ids.find((id) => id.endsWith(`_${block}`)) || this._siblings("current_agreed_power")[0];
  }

  _kw(value) {
    return value === undefined || value === null || Number.isNaN(Number(value))
      ? "–"
      : `${Number(value).toLocaleString(this._lang(), { maximumFractionDigits: 1 })} kW`;
  }

  _formatTime(iso) {
    const date = new Date(iso);
    const sameDay = date.toLocaleDateString("en-CA", { timeZone: TARIFF_TZ }) === todayString();
    return date.toLocaleString(this._lang(), {
      timeZone: TARIFF_TZ,
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      ...(sameDay ? {} : { weekday: "short" }),
    });
  }

  _formatDay(dateString, options) {
    // Date strings are UTC midnights, so format them in UTC.
    return new Date(`${dateString}T00:00:00Z`).toLocaleDateString(this._lang(), {
      timeZone: "UTC",
      ...options,
    });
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

  _moreInfo(entityId) {
    if (!entityId) return;
    // Home Assistant opens its more-info dialog for this event.
    this.dispatchEvent(
      new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }),
    );
  }

  _onClick(ev) {
    const target = ev.target.closest("[data-action]");
    if (!target) return;
    const { action } = target.dataset;
    if (action === "more-info") this._moreInfo(target.dataset.entity);
    if (action === "day") this._viewDate = target.dataset.date;
    if (action === "today") this._viewDate = null;
    if (action === "shift") this._viewDate = addDays(this._shownDate(), Number(target.dataset.days));
    if (action === "segment") this._showDetail(target);
    if (["day", "today", "shift"].includes(action)) {
      this._detail = null;
      this._render(true);
    }
  }

  _onHover(ev) {
    const target = ev.target.closest("[data-action='segment']");
    if (target) this._showDetail(target);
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

  _render(force = false) {
    if (!this._config || !this._hass) return;

    const blockState = this._hass.states[this._config.entity];
    const change = blockState && this._sibling("next_time_block_change");
    const power = blockState && this._sibling("current_agreed_power");
    const live = this._config.power_entity ? this._hass.states[this._config.power_entity] : undefined;

    // HA calls `set hass` for every state change in the house; only redraw
    // when one of our sensors changed (or the card's own state did).
    const key = [blockState, change, power, live].map((s) => s?.last_updated).join("|");
    if (!force && key === this._renderKey) return;
    this._renderKey = key;

    if (!blockState || !blockState.attributes.schedule_today) {
      this.shadowRoot.innerHTML = `${STYLE}<ha-card><div class="missing">${escapeHtml(
        this._t("missing"),
      )}</div></ha-card>`;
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
    const title = this._config.title ?? this._t("title");

    const next = change
      ? `${escapeHtml(this._t("until"))} ${escapeHtml(this._formatTime(change.state))} → ${escapeHtml(
          blockName(change.attributes.next_block),
        )}`
      : "";

    const dayLabel = isToday
      ? this._t("today")
      : this._formatDay(shown, { weekday: "short", day: "numeric", month: "short" });

    const usedBlocks = new Set((shownDay?.periods || []).map((p) => p.block));
    const legend = [1, 2, 3, 4, 5]
      .map((b) => {
        const c = BLOCK_COLORS[b];
        const classes = ["chip", isToday && b === block ? "current" : "", usedBlocks.has(b) ? "" : "unused"];
        return `<button class="${classes.join(" ")}" data-action="more-info"
            data-entity="${escapeHtml(this._agreedPowerEntity(b) || "")}">
          <span class="dot" style="background:${c.bg};color:${c.fg}">${b}</span>
          <span>${escapeHtml(this._kw(agreedByBlock[b]))}</span>
        </button>`;
      })
      .join("");

    const weekRows = week
      ? week
          .map(
            (d) => `<button class="week-row${d.date === shown ? " selected" : ""}${
              d.date === today ? " is-today" : ""
            }" data-action="day" data-date="${d.date}">
              <span class="week-label">${escapeHtml(
                this._formatDay(d.date, { weekday: "short", day: "numeric" }),
              )}</span>
              <span class="mini-bar">${this._segments(d.periods, false)}</span>
            </button>`,
          )
          .join("")
      : "";

    this.shadowRoot.innerHTML = `${STYLE}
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
            <div class="secondary">${next}</div>
          </div>
          <button class="power" data-action="more-info" data-entity="${escapeHtml(power?.entity_id || "")}">
            <div class="primary">${escapeHtml(this._kw(power?.state))}</div>
            <div class="secondary">${escapeHtml(this._t("agreed_now"))}</div>
          </button>
        </div>

        ${this._liveGauge(live, Number(power?.state))}

        <div class="nav">
          <button class="icon" data-action="shift" data-days="-1" aria-label="${escapeHtml(
            this._t("previous"),
          )}">‹</button>
          <span class="day-label">${escapeHtml(dayLabel)}</span>
          <button class="icon" data-action="shift" data-days="1" aria-label="${escapeHtml(
            this._t("next"),
          )}">›</button>
          ${isToday ? "" : `<button class="today" data-action="today">${escapeHtml(this._t("today"))}</button>`}
        </div>

        <div class="bar">
          ${shownDay ? this._segments(shownDay.periods, true, isToday ? block : null) : ""}
          ${isToday ? `<div class="marker" style="left:${(nowMinutes() / 1440) * 100}%"></div>` : ""}
        </div>
        <div class="ticks"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
        <div class="detail${this._detail ? "" : " hint"}">${escapeHtml(this._detail || this._t("tap_hint"))}</div>

        <div class="week">${weekRows}</div>

        <div class="legend-title">${escapeHtml(this._t("agreed"))}</div>
        <div class="legend">${legend}</div>
      </ha-card>`;
  }

  /** Colored bar segments for one day's periods. */
  _segments(periods, withLabels, currentBlock = null) {
    return periods
      .map((p) => {
        const start = toMinutes(p.start);
        const end = toMinutes(p.end, true);
        const left = (start / 1440) * 100;
        const width = ((end - start) / 1440) * 100;
        const c = BLOCK_COLORS[p.block];
        const dim = currentBlock !== null && p.block !== currentBlock ? " dim" : "";
        const label = withLabels && width >= 4 ? p.block : "";
        const data = withLabels
          ? `data-action="segment" data-start="${p.start}" data-end="${p.end}" data-block="${p.block}"`
          : "";
        return `<div class="segment${dim}" ${data}
          style="left:${left}%;width:${width}%;background:${c.bg};color:${c.fg}">${label}</div>`;
      })
      .join("");
  }

  /** Live power against the current block's agreed power. */
  _liveGauge(live, agreed) {
    if (!this._config.power_entity) return "";
    const kw = toKw(live);
    if (kw === undefined || !agreed) {
      return `<div class="gauge-text secondary">${escapeHtml(this._t("power_now"))}: –</div>`;
    }
    const ratio = kw / agreed;
    const scale = Math.max(agreed * 1.25, kw * 1.05);
    const level = ratio >= 1 ? "over" : ratio >= 0.8 ? "near" : "ok";
    const text =
      ratio >= 1
        ? `${this._t("over_by")} ${this._kw(kw - agreed)}`
        : `${Math.round(ratio * 100)} % ${this._t("of")} ${this._kw(agreed)}`;
    return `<button class="gauge" data-action="more-info" data-entity="${escapeHtml(this._config.power_entity)}">
        <div class="gauge-text">
          <span class="secondary">${escapeHtml(this._t("power_now"))}</span>
          <span class="primary">${escapeHtml(this._kw(kw))}</span>
          <span class="secondary ${level}">${escapeHtml(text)}</span>
        </div>
        <div class="gauge-track">
          <div class="gauge-fill ${level}" style="width:${Math.min(100, (kw / scale) * 100)}%"></div>
          <div class="gauge-limit" style="left:${(agreed / scale) * 100}%"></div>
        </div>
      </button>`;
  }
}

const STYLE = `<style>
  ha-card { padding: 16px; }
  button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer;
           text-align: inherit; }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 6px; }
  .missing { color: var(--secondary-text-color); }
  .header { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .title { font-size: 1.1em; font-weight: 500; color: var(--primary-text-color); }
  .meta, .secondary, .ticks, .legend-title, .detail { color: var(--secondary-text-color); font-size: 0.85em; }
  .primary { font-size: 1.05em; font-weight: 500; color: var(--primary-text-color); }
  .now { display: flex; align-items: center; gap: 12px; margin: 14px 0; }
  .badge { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center;
           font-size: 1.5em; font-weight: 600; flex: none; text-align: center; }
  .info { flex: 1; min-width: 0; }
  .power { text-align: right; }

  .gauge { display: block; width: 100%; margin-bottom: 14px; }
  .gauge-text { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; }
  .gauge-text .primary { margin-right: auto; }
  .gauge-track { position: relative; height: 10px; border-radius: 5px; background: var(--divider-color); }
  .gauge-fill { height: 100%; border-radius: 5px; transition: width 0.4s ease; }
  .gauge-limit { position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px;
                 background: var(--primary-text-color); }
  .ok { background-color: var(--success-color, #43a047); }
  .near { background-color: var(--warning-color, #fb8c00); }
  .over { background-color: var(--error-color, #e53935); }
  span.ok, span.near, span.over { background: none; }
  span.near { color: var(--warning-color, #fb8c00); }
  span.over { color: var(--error-color, #e53935); font-weight: 600; }

  .nav { display: flex; align-items: center; gap: 4px; margin-bottom: 6px; }
  .nav .icon { width: 28px; height: 28px; border-radius: 50%; font-size: 1.3em; line-height: 1;
               display: grid; place-items: center; }
  .nav .icon:hover, .today:hover { background: var(--secondary-background-color); }
  .day-label { min-width: 90px; text-align: center; font-weight: 500; color: var(--primary-text-color); }
  .today { margin-left: auto; padding: 2px 10px; border-radius: 12px; font-size: 0.85em;
           border: 1px solid var(--divider-color); }

  .bar { position: relative; height: 30px; border-radius: 8px; overflow: hidden; background: var(--divider-color); }
  .segment { position: absolute; top: 0; bottom: 0; display: grid; place-items: center;
             font-size: 0.8em; font-weight: 600; box-shadow: inset -1px 0 0 rgba(0, 0, 0, 0.15); }
  .bar .segment { cursor: pointer; }
  .bar .segment:hover { filter: brightness(1.1); }
  .segment.dim { opacity: 0.55; }
  .marker { position: absolute; top: -2px; bottom: -2px; width: 3px; margin-left: -1.5px;
            background: var(--primary-text-color); border-radius: 2px; pointer-events: none; }
  .ticks { display: flex; justify-content: space-between; margin-top: 4px; }
  .detail { margin-top: 6px; min-height: 1.3em; color: var(--primary-text-color); }
  .detail.hint { color: var(--secondary-text-color); }

  .week { display: grid; gap: 4px; margin-top: 12px; }
  .week-row { display: flex; align-items: center; gap: 8px; padding: 2px 4px; border-radius: 6px; }
  .week-row:hover { background: var(--secondary-background-color); }
  .week-row.selected { background: var(--secondary-background-color); }
  .week-label { width: 56px; flex: none; font-size: 0.8em; color: var(--secondary-text-color); }
  .week-row.is-today .week-label { color: var(--primary-text-color); font-weight: 600; }
  .mini-bar { position: relative; flex: 1; height: 10px; border-radius: 3px; overflow: hidden; }

  .legend-title { margin-top: 12px; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .chip { display: flex; align-items: center; gap: 6px; padding: 3px 10px 3px 3px; border-radius: 16px;
          border: 1px solid var(--divider-color); color: var(--primary-text-color); font-size: 0.9em; }
  .chip:hover { background: var(--secondary-background-color); }
  .chip.current { border-color: var(--primary-text-color); font-weight: 600; }
  .chip.unused { opacity: 0.5; }
  .dot { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center;
         font-size: 0.8em; font-weight: 600; }
</style>`;

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, MojElektroTimeBlockCard);
  // Makes the card show up in the dashboard's "Add card" dialog.
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TYPE,
    name: "Moj elektro time blocks",
    description: "Network tariff time blocks by day and week, agreed power and live power.",
    preview: true,
    documentationURL: "https://github.com/mluksic/ha-mojelektro",
  });
}
