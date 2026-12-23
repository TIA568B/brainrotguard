/* KidSafe Watch card for Home Assistant. One file, no build step, no token: it only calls HA services.
 *
 *   type: custom:kidsafe-card
 *   entity: media_player.<profile>
 */
const KIDSAFE_STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  .wrap { display: flex; flex-direction: column; gap: 12px; padding: 16px; color: var(--primary-text-color); }
  .top { display: flex; gap: 12px; align-items: center; }
  .thumb { width: 128px; height: 72px; flex: none; border-radius: 8px; object-fit: cover;
           background: var(--secondary-background-color); }
  .thumb[hidden] { display: none; }
  .meta { min-width: 0; flex: 1; }
  .title { font-size: 1.1em; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub { color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
  .fill { height: 100%; width: 0; background: var(--primary-color); }
  .times { display: flex; color: var(--secondary-text-color); font-size: 0.9em; }
  .facts { display: flex; flex-wrap: wrap; gap: 4px 16px; color: var(--secondary-text-color); font-size: 0.9em; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .label { color: var(--secondary-text-color); font-size: 0.85em; margin-right: 4px; }
  button { font: inherit; cursor: pointer; padding: 8px 12px; border-radius: 8px; min-height: 36px;
           border: 1px solid var(--divider-color); background: var(--card-background-color);
           color: var(--primary-text-color); }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; }
  button.danger { color: var(--error-color); border-color: var(--error-color); }
  button.sure { background: var(--error-color); color: var(--text-primary-color, #fff); border-color: transparent; }
  button:disabled { opacity: 0.4; cursor: default; }
  .msg { color: var(--error-color); font-size: 0.9em; min-height: 1.2em; }
  .state { color: var(--secondary-text-color); }
  @media (max-width: 400px) {
    .top { flex-direction: column; align-items: stretch; }
    .thumb { width: 100%; height: auto; aspect-ratio: 16 / 9; }
    .row { flex-direction: column; align-items: stretch; }
    button { width: 100%; }
    .label { margin: 0; }
  }
`;

function ksFormatClock(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const two = (n) => (n < 10 ? '0' + n : String(n));
  return h ? h + ':' + two(m) + ':' + two(s) : m + ':' + two(s);
}

function ksFormatSpan(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return sec + ' s';
  const min = Math.round(sec / 60);
  const h = Math.floor(min / 60), m = min % 60;
  if (h && m) return h + ' h ' + m + ' min';
  return h ? h + ' h' : m + ' min';
}

function ksHourMinute(iso) {
  const d = new Date(iso);
  return isNaN(d) ? '' : d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
}

class KidSafeCard extends HTMLElement {
  constructor() {
    super();
    this._hass = null;
    this._config = null;
    this._stateObj = null;
    this._timer = null;
    this._confirming = false;
    this._built = false;
    this.attachShadow({mode: 'open'});
  }

  setConfig(config) {
    if (!config || typeof config.entity !== 'string' || config.entity.indexOf('media_player.') !== 0) {
      throw new Error('KidSafe card: set "entity" to a media_player entity of KidSafe Watch');
    }
    this._config = config;
    this._stateObj = null;
    if (this._built) this._update();
  }

  set hass(hass) {
    this._hass = hass;
    const next = this._config ? hass.states[this._config.entity] : null;
    if (next === this._stateObj && this._built) return;
    this._stateObj = next;
    if (!this._built) this._build();
    this._update();
  }

  connectedCallback() {
    if (this._timer) return;
    this._timer = setInterval(() => this._tick(), 1000);
  }

  disconnectedCallback() {
    if (this._timer) clearInterval(this._timer);
    this._timer = null;
  }

  getCardSize() { return 4; }

  static getStubConfig(hass) {
    const ids = Object.keys((hass && hass.states) || {}).filter((id) => {
      const a = hass.states[id].attributes || {};
      return id.indexOf('media_player.') === 0 && 'session_seconds' in a && 'timer' in a;
    });
    return {entity: ids[0] || ''};
  }

  _el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  _button(label, cls, onClick) {
    const b = this._el('button', cls, label);
    b.type = 'button';
    b.addEventListener('click', onClick);
    return b;
  }

  _build() {
    const root = this.shadowRoot;
    const style = document.createElement('style');
    style.textContent = KIDSAFE_STYLE;
    const card = document.createElement('ha-card');
    const wrap = this._el('div', 'wrap');

    const top = this._el('div', 'top');
    this._img = this._el('img', 'thumb');
    this._img.alt = '';
    this._img.hidden = true;
    const meta = this._el('div', 'meta');
    this._title = this._el('div', 'title');
    this._channel = this._el('div', 'sub');
    this._status = this._el('div', 'state');
    meta.append(this._title, this._channel, this._status);
    top.append(this._img, meta);

    this._barWrap = this._el('div', 'bar');
    this._fill = this._el('div', 'fill');
    this._barWrap.append(this._fill);
    const times = this._el('div', 'times');
    this._pos = this._el('span');
    times.append(this._pos);
    this._facts = this._el('div', 'facts');
    this._session = this._el('span');
    this._left = this._el('span');
    this._timerInfo = this._el('span');
    this._facts.append(this._session, this._left, this._timerInfo);

    const controls = this._el('div', 'row');
    this._playPause = this._button('Pause', 'primary', () => this._call('media_player', 'media_play_pause', {}));
    this._random = this._button('Random video', '', () => this._call('media_player', 'media_next_track', {}));
    controls.append(this._playPause, this._random);

    const sleep = this._el('div', 'row');
    sleep.append(this._el('span', 'label', 'Sleep timer'));
    [15, 30, 60].forEach((min) => {
      sleep.append(this._button(min + ' min', '', () => this._call('kidsafe', 'set_timer', {minutes: min}, true)));
    });
    this._cancel = this._button('Cancel', '', () => this._call('kidsafe', 'cancel_timer', {}, true));
    sleep.append(this._cancel);

    this._killRow = this._el('div', 'row');
    this._msg = this._el('div', 'msg');
    wrap.append(top, this._barWrap, times, this._facts, controls, sleep, this._killRow, this._msg);
    card.append(wrap);
    root.append(style, card);
    this._built = true;
    this._renderKill();
  }

  _renderKill() {
    this._killRow.replaceChildren();
    if (!this._confirming) {
      this._killRow.append(this._button('Close the app', 'danger', () => {
        this._confirming = true;
        this._renderKill();
      }));
      return;
    }
    this._killRow.append(
      this._el('span', 'label', 'Close the app for 30 min?'),
      this._button('Yes, close it', 'sure', () => {
        this._confirming = false;
        this._renderKill();
        this._call('kidsafe', 'kill', {minutes: 30}, true);
      }),
      this._button('No', '', () => {
        this._confirming = false;
        this._renderKill();
      }),
    );
  }

  _call(domain, service, data, global) {
    if (!this._hass || !this._config) return Promise.resolve();
    const payload = global ? data : Object.assign({entity_id: this._config.entity}, data);
    this._msg.textContent = '';
    return this._hass.callService(domain, service, payload).catch((err) => {
      this._msg.textContent = (err && err.message) || 'The command failed.';
    });
  }

  _attrs() { return (this._stateObj && this._stateObj.attributes) || {}; }

  // Seconds into the video now: the last report plus the time since, while it plays.
  _position() {
    const a = this._attrs();
    let pos = Number(a.media_position) || 0;
    if (this._stateObj.state === 'playing' && a.media_position_updated_at) {
      pos += (Date.now() - new Date(a.media_position_updated_at).getTime()) / 1000;
    }
    const dur = Number(a.media_duration) || 0;
    return dur ? Math.min(Math.max(pos, 0), dur) : Math.max(pos, 0);
  }

  _tick() {
    if (!this._built || !this._stateObj) return;
    this._paintProgress();
  }

  _paintProgress() {
    const dur = Number(this._attrs().media_duration) || 0;
    const live = this._stateObj.state === 'playing' || this._stateObj.state === 'paused';
    const pos = live ? this._position() : 0;
    this._pos.textContent = live ? ksFormatClock(pos) + (dur ? ' / ' + ksFormatClock(dur) : '') : '';
    this._fill.style.width = live && dur ? Math.min(100, (pos / dur) * 100) + '%' : '0';
  }

  _update() {
    if (!this._built) return;
    const s = this._stateObj;
    if (!s) {
      this._title.textContent = 'Entity not found';
      this._channel.textContent = this._config ? this._config.entity : '';
      this._status.textContent = '';
      this._img.hidden = true;
      [this._playPause, this._random].forEach((b) => { b.disabled = true; });
      return;
    }
    const a = s.attributes || {};
    const live = s.state === 'playing' || s.state === 'paused';
    const off = s.state === 'off';
    const unavailable = s.state === 'unavailable' || s.state === 'unknown';
    this._title.textContent = live ? (a.media_title || '') : (a.friendly_name || '');
    this._channel.textContent = live ? (a.media_artist || '') : '';
    if (live && a.entity_picture) {
      this._img.src = a.entity_picture;
      this._img.hidden = false;
    } else {
      this._img.hidden = true;
    }
    this._status.textContent = unavailable ? 'Cannot reach KidSafe'
      : off ? 'App closed' + (a.killed_until ? ' until ' + ksHourMinute(a.killed_until) : '')
      : live ? '' : 'Not playing';
    this._playPause.textContent = s.state === 'playing' ? 'Pause' : 'Play';
    this._playPause.disabled = !live;
    this._random.disabled = !live;
    this._session.textContent = typeof a.session_seconds === 'number' ? 'Watching for ' + ksFormatSpan(a.session_seconds) : '';
    this._left.textContent = typeof a.remaining_seconds === 'number' ? ksFormatSpan(a.remaining_seconds) + ' left' : '';
    this._timerInfo.textContent = a.timer === 'running' && a.timer_ends_at ? 'Sleep timer at ' + ksHourMinute(a.timer_ends_at)
      : a.timer === 'done' ? 'Sleep timer has gone off' : '';
    this._cancel.disabled = a.timer === 'none' || !a.timer;
    this._paintProgress();
  }
}

if (!customElements.get('kidsafe-card')) customElements.define('kidsafe-card', KidSafeCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === 'kidsafe-card')) {
  window.customCards.push({
    type: 'kidsafe-card',
    name: 'KidSafe Watch',
    description: 'What a child is watching, with pause, random video, sleep timer and close the app.',
  });
}
