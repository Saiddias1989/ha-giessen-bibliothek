const loanSensor = 'sensor.stadtbibliothek_ausleihen';
const accountUrl = 'https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-user.pl';
const isoDate = /^\d{4}-\d{2}-\d{2}$/;
const coverUrl = /^https:\/\/cover\.ekz\.de\/[0-9X-]{8,25}\.(?:jpe?g|png)$/i;
const responseMessages = {
  renewed: 'Die Bibliothek hat die Verlängerung bestätigt.',
  changed: 'Die Ausleihe hat sich inzwischen geändert. Prüfe die aktualisierte Liste.',
  denied: 'Die Bibliothek hat die Verlängerung abgelehnt.',
  auth: 'Bitte verbinde das Bibliothekskonto in Home Assistant erneut.',
  unavailable: 'Das Bibliothekskonto ist gerade nicht erreichbar.',
  unconfirmed: 'Die Verlängerung konnte nicht bestätigt werden. Prüfe die Frist im Bibliothekskonto, bevor du es erneut versuchst.'
};

function formatDate(iso) {
  return isoDate.test(iso) ? iso.split('-').reverse().join('.') : 'unbekannt';
}

function renewalDetails(loan) {
  const count = loan.renewals_left;
  const balance = count === 0 ? 'Keine Verlängerungen übrig'
    : Number.isInteger(count)
      ? count + (Number.isInteger(loan.renewals_allowed) ? ' von ' + loan.renewals_allowed : '') + ' Verlängerungen übrig'
      : '';
  const status = loan.renewable_from ? 'frühestens ' + formatDate(loan.renewable_from)
    : loan.renewal_note && count !== 0 ? loan.renewal_note
      : loan.can_renew_online && count !== 0 ? 'online möglich' : '';
  return [balance, status].filter(Boolean).join(' · ') || 'Restliche Verlängerungen unbekannt';
}

function element(tag, className = '', text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function checkoutRevision(loan) {
  return JSON.stringify([loan.entryId, loan.issue_id, loan.due, loan.renewals_left]);
}

function dayKey(now, zone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('de-DE', {
    timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(now).map(part => [part.type, part.value]));
  return parts.year + '-' + parts.month + '-' + parts.day;
}

function millis(day) {
  return Date.parse(day + 'T00:00:00Z');
}

class SaidLibraryLoans extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: 'open'}).innerHTML = `
      <style>
        :host{display:block;color:var(--primary-text-color,#f4f0e9)}
        *{box-sizing:border-box}
        ha-card{padding:clamp(12px,3vw,19px);border-radius:16px;background:var(--ha-card-background,#26303e)}
        [hidden]{display:none!important}
        .library-views{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
        .library-views button[aria-pressed=true]{border-color:var(--primary-color,#b7d5bd);font-weight:650}
        .catalog-search{display:flex;flex-wrap:wrap;align-items:end;gap:8px;margin-bottom:10px}
        .catalog-search label{display:grid;gap:4px;font-size:13px}
        .catalog-search label:first-child{flex:1 1 155px}
        .catalog-search :is(input,select){min-height:36px;border-radius:8px;padding:5px 8px;
          color:var(--primary-text-color);background:var(--card-background-color,#26303e);
          border:1px solid var(--divider-color,#ffffff24);font:inherit;min-width:0}
        .catalog-hit{display:grid;grid-template-columns:1fr;gap:4px;font-size:13px}
        .catalog-hit>a:first-child{font-weight:650}.catalog-more{margin-top:8px}
        p{margin:0} header{display:grid;gap:6px;margin:0 0 7px}
        h2{margin:0 0 2px;font-size:19px;font-weight:650}
        .summary{font-size:14px;font-weight:650}
        .feedback{font-size:13px;color:#edc395;overflow-wrap:anywhere}
        .feedback[data-success=true]{color:#addab6}
        .feedback:empty{display:none}
        ul{list-style:none;padding:0;margin:0}
        li{display:grid;grid-template-columns:52px minmax(0,1fr);gap:10px 13px;
           padding:12px 0;border-bottom:1px solid var(--divider-color,#ffffff14)}
        li:last-child{border-bottom:0}
        .cover{position:relative;display:grid;place-items:center;align-self:start;min-height:73px;
          width:52px;overflow:hidden;border-radius:7px;background:#ffffff0b}
        .cover img{display:block;position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:var(--ha-card-background,#26303e)}
        .copy{display:grid;align-content:start;gap:4px;min-width:0;overflow-wrap:anywhere}
        .title{font-weight:650;line-height:1.28}
        small{font-size:12px;color:var(--secondary-text-color,#a9afbf)}
        .due{font-size:13px}.due[data-soon=true]{color:#f3be89}
        .actions{display:flex;align-items:center;flex-wrap:wrap;gap:6px 8px;margin-top:3px}
        .prompt{font-size:12px;flex-basis:100%}
        button{font:inherit;font-size:12px;min-height:36px;border-radius:9px;padding:5px 11px;cursor:pointer;
          color:inherit;background:#ffffff0c;border:1px solid #ffffff24}
        button.primary{background:#b7d5bd;color:#162e24;border-color:#b7d5bd;font-weight:650}
        button:focus-visible,a:focus-visible{outline:2px solid #b7d5bd;outline-offset:3px}
        button:disabled{opacity:.55;cursor:default}
        footer{margin-top:7px;padding-top:10px;border-top:1px solid var(--divider-color,#ffffff14)}
        a{color:inherit;text-underline-offset:3px;font-size:13px}
        @media(max-width:370px){li{grid-template-columns:44px minmax(0,1fr);gap:8px}.cover{width:44px;min-height:62px}}
      </style>
      <ha-card>
        <h2 hidden>Stadtbibliothek Gießen</h2>
        <nav class="library-views" aria-label="Bibliotheksansicht">
          <button type="button" data-view="loans" aria-pressed="true">Ausgeliehen</button>
          <button type="button" data-view="catalog" aria-pressed="false">Katalog</button>
          <button type="button" data-view="wishes" aria-pressed="false">Wunschzettel</button>
        </nav>
        <section data-panel="loans">
        <header><p class="summary"></p><p class="feedback" role="status"></p><div class="fees"></div><div class="batch"></div></header>
        <ul aria-label="Ausgeliehene Medien"></ul>
        <footer><a href="${accountUrl}" target="_blank" rel="noopener noreferrer">Bibliothekskonto öffnen</a> · <a href="https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-readingrecord.pl" target="_blank" rel="noopener noreferrer">Ausleihverlauf</a> · <a href="https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-shelves.pl?op=list" target="_blank" rel="noopener noreferrer">Listen</a></footer>
        </section>
        <section data-panel="catalog" hidden aria-label="Katalog">
          <form class="catalog-search">
            <label>Suchbegriff<input name="query" type="search" required minlength="2" maxlength="120" placeholder="z. B. Pettersson"></label>
            <label>Suchfeld<select name="field">
              <option value="all">Alles</option><option value="title">Titel</option>
              <option value="author">Autor</option><option value="isbn">ISBN</option>
            </select></label>
            <button type="submit" class="primary">Suchen</button>
          </form>
          <p class="catalog-status" role="status"></p>
          <ul class="catalog-results" aria-label="Katalogtreffer"></ul>
          <p class="catalog-more"></p>
        </section>
      <section data-panel="wishes" hidden aria-label="Familien-Wunschzettel">
        <p>Gemeinsamer Wunschzettel. Prüfung um 8 und 18 Uhr. Vormerkungen nur im Bibliotheksportal.</p>
        <form class="catalog-search wish-form">
          <label>Titel oder Autor<input name="query" type="search" required minlength="2" maxlength="120" placeholder="z. B. Findus"></label>
          <label>Suchen nach<select name="field"><option value="title">Titel</option><option value="author">Autor</option></select></label>
          <button type="submit" class="primary">Wunsch merken</button>
        </form>
        <p class="wish-status" role="status"></p>
        <ul class="catalog-results" aria-label="Gespeicherte Wünsche"></ul>
      </section></ha-card>`;
    this._summary = this.shadowRoot.querySelector('.summary');
    this._feedback = this.shadowRoot.querySelector('.feedback');
    this._list = this.shadowRoot.querySelector('ul');
    for (const toggle of this.shadowRoot.querySelectorAll('[data-view]')) {
      toggle.addEventListener('click', () => this._setView(toggle.dataset.view));
    }
    this.shadowRoot.querySelector('.catalog-search').addEventListener('submit', event => {
      event.preventDefault();
      this._searchCatalog();
    });
    this.shadowRoot.querySelector('.wish-form').addEventListener('submit', event => {
      event.preventDefault();
      const query = event.currentTarget.querySelector('input');
      const field = event.currentTarget.querySelector('select');
      this._wishlist('add', {query:query.value.trim(), field:field.value});
    });
    this._blockedRevision = new Set();
    this._selection = new Set();
  }

  setConfig(config) {
    this.shadowRoot.querySelector('h2').hidden = !config.show_title;
  }

  getCardSize() { return 7; }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  _setView(view) {
    if (view === 'wishes') this._wishlist();
    for (const name of ['loans', 'catalog', 'wishes']) {
      const shown = name === view;
      this.shadowRoot.querySelector('[data-panel="' + name + '"]').hidden = !shown;
      this.shadowRoot.querySelector('[data-view="' + name + '"]').setAttribute('aria-pressed', String(shown));
    }
  }

  async _wishlist(action = 'list', extra = {}) {
    if (this._wishlistBusy) return;
    const panel = this.shadowRoot.querySelector('[data-panel="wishes"]');
    const status = panel.querySelector('.wish-status');
    const list = panel.querySelector('.catalog-results');
    const form = panel.querySelector('form');
    const editable = [...form.querySelectorAll('input, select, button')];
    this._wishlistBusy = true;
    editable.forEach(el => { el.disabled = true; });
    list.querySelectorAll('button').forEach(el => { el.disabled = true; });
    status.textContent = action === 'add' ? 'Wunsch wird gespeichert …' : 'Wunschzettel wird geladen …';
    try {
      const answer = await this._hass.callWS({type:'giessen_bibliothek/wishes', action, ...extra});
      if (answer.error) {
        status.textContent = {
          duplicate: 'Den Wunsch habt ihr schon gespeichert.',
          limit: 'Der Wunschzettel ist voll (20 Wünsche).',
          invalid: 'Gib bitte einen Titel oder Autor ein.'
        }[answer.error] || 'Der Wunsch konnte nicht gespeichert werden.';
        return;
      }
      if (action === 'add') form.querySelector('input').value = '';
      status.textContent = answer.items.length
        ? (action === 'add' ? 'Wunsch gespeichert.' : '')
        : 'Noch keine Wünsche eingetragen.';
      list.replaceChildren();
      for (const wish of answer.items) {
        const row = element('li', 'catalog-hit');
        const label = wish.field === 'author' ? 'Autor: ' : 'Titel: ';
        row.append(element('strong', '', label + wish.query));
        const hits = wish.hits || [];
        const available = hits.some(h => h.stock === 'available');
        const unknown = hits.some(h => h.stock === 'unknown');
        const text = available ? '✓ Ausleihbar in Gießen'
          : unknown ? 'Verfügbarkeit nicht eindeutig'
          : hits.length ? 'Derzeit nicht ausleihbar'
          : wish.checked ? 'Noch kein Treffer' : 'Wartet auf erste Prüfung';
        row.append(element('span', '', wish.error
          ? 'Katalog gerade nicht erreichbar. ' + (wish.checked ? 'Letzter Stand: ' + text : '')
          : text));
        if (wish.checked) row.append(element('small', '', 'Geprüft: ' + new Date(wish.checked).toLocaleString('de-DE', {dateStyle:'short', timeStyle:'short'})));
        for (const hit of hits) {
          const detail = this._catalogLink(hit.detail_url, 'opac-detail.pl', hit.title);
          if (detail) row.append(detail);
          if (hit.author) row.append(element('small', '', hit.author));
          row.append(element('small', '', hit.availability));
          if (hit.stock === 'unavailable') {
            const hold = this._catalogLink(hit.hold_url, 'opac-reserve.pl', 'Vormerkung im Portal prüfen (1 €)');
            if (hold) row.append(hold);
          }
        }
        const more = this._catalogLink(wish.url, 'opac-search.pl', 'Alle Katalogtreffer ansehen');
        if (more) row.append(more);
        const remove = element('button', '', 'Wunsch entfernen');
        remove.type = 'button';
        remove.setAttribute('aria-label', 'Wunsch entfernen: ' + wish.query);
        remove.addEventListener('click', () => this._wishlist('remove', {wish_id:wish.id}));
        row.append(remove);
        list.append(row);
      }
    } catch (error) {
      status.textContent = 'Wunschzettel momentan nicht erreichbar. Öffne den Reiter gleich nochmal.';
    } finally {
      this._wishlistBusy = false;
      editable.forEach(el => { el.disabled = false; });
      list.querySelectorAll('button').forEach(el => { el.disabled = false; });
    }
  }

  _catalogLink(raw, path, label) {
    try {
      const url = new URL(raw);
      if (url.origin !== 'https://sb-giessen.lmscloud.net' ||
          url.username || url.password || url.pathname !== '/cgi-bin/koha/' + path) return null;
      const link = element('a', '', label);
      link.href = url.href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      return link;
    } catch { return null; }
  }

  async _searchCatalog() {
    const form = this.shadowRoot.querySelector('.catalog-search');
    const status = this.shadowRoot.querySelector('.catalog-status');
    const results = this.shadowRoot.querySelector('.catalog-results');
    const more = this.shadowRoot.querySelector('.catalog-more');
    const query = form.elements.namedItem('query').value.trim();
    const field = form.elements.namedItem('field').value;
    const submit = form.querySelector('button');
    if (submit.disabled) return;
    if (query.length < 2 || query.length > 120) {
      status.textContent = 'Gib 2 bis 120 Zeichen ein.';
      return;
    }
    const hass = this._hass;
    if (!hass || hass.connected === false || typeof hass.callWS !== 'function') {
      status.textContent = 'Home Assistant ist gerade nicht verbunden.';
      return;
    }
    submit.disabled = true;
    results.replaceChildren();
    more.replaceChildren();
    status.textContent = 'Suche im Gießener Katalog …';
    try {
      const response = await hass.callWS({type: 'giessen_bibliothek/catalog_search', query, field});
      if (response?.status === 'busy') {
        status.textContent = 'Der Katalog wird gerade abgefragt. Versuch es gleich nochmal.';
        return;
      }
      if (response?.status !== 'ok' || !Array.isArray(response.hits)) {
        status.textContent = 'Der Katalog ist momentan nicht erreichbar.';
        return;
      }
      status.textContent = response.hits.length ? 'Treffer für „' + query + '“ (bis zu 20)' :
        'Keine Treffer für „' + query + '“.';
      for (const hit of response.hits) {
        const row = element('li', 'catalog-hit');
        const detail = this._catalogLink(hit.detail_url, 'opac-detail.pl', hit.title);
        row.append(detail || element('strong', '', hit.title));
        if (hit.author) row.append(element('small', '', hit.author));
        row.append(element('span', '', hit.availability || 'Verfügbarkeit im Katalog prüfen'));
        const hold = this._catalogLink(hit.hold_url, 'opac-reserve.pl', 'Im Bibliotheksportal vormerken (1 €)');
        if (hold) row.append(hold);
        results.append(row);
      }
      const full = this._catalogLink(response.url, 'opac-search.pl', 'Alle Ergebnisse im Katalog öffnen');
      if (full && response.hits.length) more.append(full);
    } catch (error) {
      status.textContent = error?.code === 'unknown_command' ?
        'Aktualisiere auch die Integration, nicht nur diese Karte.' : 'Die Suche ist fehlgeschlagen.';
    } finally {
      submit.disabled = false;
    }
  }

  _getLoans() {
    const states = this._hass?.states || {};
    const accounts = Object.entries(states).filter(([id, sensor]) =>
      id === loanSensor || sensor.attributes?.bibliothek_entry_id);
    const valid = accounts.filter(([, sensor]) => /^\d+$/.test(sensor.state) && Array.isArray(sensor.attributes.ausleihen));
    this._partial = valid.length < accounts.length;
    this._fees = valid.map(([, sensor]) => sensor.attributes.offene_gebuehren_cent);
    if (!valid.length || this._hass.connected === false) return null;
    return valid.flatMap(([, sensor]) => sensor.attributes.ausleihen.map(loan => ({
      ...loan, entryId: sensor.attributes.bibliothek_entry_id, account: sensor.attributes.friendly_name
    }))).sort((a,b) => a.due.localeCompare(b.due));

  }

  _canRenew(loan) {
    return this._hass?.user?.is_admin === true && typeof this._hass.callWS === 'function' &&
      !loan.reserved_by_other && loan.can_renew_online && loan.renewals_left !== 0 && /^[0-9]{1,15}$/.test(loan.issue_id ?? '') &&
      isoDate.test(loan.due) && !this._blockedRevision.has(checkoutRevision(loan));
  }

  _message(text, success = false) {
    this._feedback.dataset.success = String(success);
    this._feedback.textContent = text;
  }

  render() {
    const loans = this._getLoans();
    const day = dayKey(Date.now(), this._hass?.config?.time_zone || 'Europe/Berlin');
    if (this._confirmation && !loans?.some(loan => checkoutRevision(loan) === this._confirmation && this._canRenew(loan))) {
      this._confirmation = null;
      this._message(responseMessages.changed);
    }
    const signature = JSON.stringify([loans, this._partial, this._hass?.user?.is_admin, this._confirmation,
      this._pending, this._blockedRevision.size, this._fees, [...this._selection], this._batchConfirm, day]);
    if (signature === this._signature) return;
    this._signature = signature;
    this._summary.textContent = !loans ? 'Das Bibliothekskonto ist gerade nicht verfügbar.'
      : !loans.length ? 'Du hast gerade keine Medien ausgeliehen.'
        : loans.length + (loans.length === 1 ? ' Ausleihe' : ' Ausleihen') + ' · nach Rückgabedatum';
    if (this._partial && loans) this._summary.textContent += ' · Ein Konto ist nicht verfügbar';
    const fees = this.shadowRoot.querySelector('.fees');
    const owed = this._fees.filter(value => Number.isInteger(value) && value > 0).reduce((sum, value) => sum + value, 0);
    fees.textContent = owed ? 'Offene Gebühren · ' + (owed / 100).toLocaleString('de-DE', {style:'currency',currency:'EUR'}) : '';
    const selected = (loans || []).filter(loan => this._selection.has(checkoutRevision(loan)) && this._canRenew(loan));
    const batch = this.shadowRoot.querySelector('.batch');
    batch.replaceChildren();
    if (selected.length > 1) {
      const button = element('button', '', this._batchConfirm === JSON.stringify(selected.map(checkoutRevision)) ? selected.length + ' Verlängerungen bestätigen' : 'Markierte verlängern (' + selected.length + ')');
      button.type = 'button';
      button.disabled = Boolean(this._pending);
      button.addEventListener('click', () => {
        if (this._batchConfirm === JSON.stringify(selected.map(checkoutRevision))) this._renewSelected(selected);
        else { this._batchConfirm = JSON.stringify(selected.map(checkoutRevision)); this.render(); }
      });
      batch.append(button);
    }
    this._list.replaceChildren();
    let previous;
    (loans || []).forEach((loan, index) => {
      if (previous !== loan.due) {
        const heading = element('li', '', 'Rückgabe am ' + formatDate(loan.due));
        heading.style.display = 'block';
        heading.style.fontWeight = 'bold';
        this._list.append(heading);
        previous = loan.due;
      }
      this._list.append(this._row(loan, day, index));
    });
  }

  _row(loan, day, index) {
    const item = element('li');
    const art = element('span', 'cover');
    art.setAttribute('aria-hidden', 'true');
    const icon = element('ha-icon');
    icon.setAttribute('icon', 'mdi:book-outline');
    art.append(icon);
    if (coverUrl.test(loan.cover_url ?? '')) {
      const image = element('img');
      image.alt = '';
      image.loading = 'lazy';
      image.referrerPolicy = 'no-referrer';
      image.addEventListener('error', () => image.remove(), {once: true});
      image.src = loan.cover_url;
      art.append(image);
    }
    const copy = element('div', 'copy');
    copy.append(element('strong', 'title', loan.title));
    if (loan.account) copy.append(element('small', '', loan.account));
    if (loan.author) copy.append(element('small', '', loan.author));
    const remaining = (millis(loan.due) - millis(day)) / 86400000;
    const due = element('span', 'due', 'Rückgabe ' + formatDate(loan.due) +
      (remaining < 0 ? ' · überfällig' : remaining === 0 ? ' · heute' :
        remaining === 1 ? ' · morgen' : remaining <= 5 ? ' · in ' + remaining + ' Tagen' : ''));
    due.dataset.soon = String(remaining <= 5);
    const status = loan.reserved_by_other ? 'Vorgemerkt · Verlängerung gesperrt' : loan.renewals_left === 0 ? 'Verlängerungen ausgeschöpft'
      : loan.renewable_from && loan.renewable_from > day ? 'Später verlängerbar'
      : loan.can_renew_online ? 'Jetzt verlängerbar' : 'Online-Verlängerung nicht angeboten';
    copy.append(due, element('strong', 'due', status), element('small', '', renewalDetails(loan)));
    const revision = checkoutRevision(loan);
    if (this._canRenew(loan) || this._pending === revision) {
      const actions = element('div', 'actions');
      const label = element('label', '', ' Auswählen');
      const pick = element('input');
      pick.type = 'checkbox';
      pick.checked = this._selection.has(revision);
      pick.disabled = Boolean(this._pending);
      pick.setAttribute('aria-label', loan.title + ' für Sammelverlängerung auswählen');
      pick.addEventListener('change', () => {
        if (pick.checked) this._selection.add(revision);
        else this._selection.delete(revision);
        this._batchConfirm = false;
        this.render();
      });
      label.prepend(pick);
      actions.append(label);
      const control = (caption, className, handler) => {
        const button = element('button', className, caption);
        button.type = 'button';
        button.disabled = !!this._pending;
        button.addEventListener('click', handler);
        actions.append(button);
        return button;
      };
      if (this._pending === revision) {
        actions.append(element('small', '', 'Wird verlängert …'));
      } else if (this._confirmation === revision) {
        const prompt = element('span', 'prompt', 'Dieses Medium um eine Leihfrist verlängern?');
        prompt.id = 'sa-library-confirm-' + index;
        actions.append(prompt);
        const confirm = control('Jetzt verlängern', 'primary', () => this._renew(loan));
        confirm.dataset.confirm = 'true';
        confirm.setAttribute('aria-describedby', prompt.id);
        control('Abbrechen', '', () => {
          this._confirmation = null;
          this.render();
          this.shadowRoot.querySelector('[data-start="' + index + '"]')?.focus();
        });
      } else {
        const open = control('Verlängern', '', () => {
          this._confirmation = revision;
          this._message('');
          this.render();
          this.shadowRoot.querySelector('[data-confirm]')?.focus();
        });
        open.dataset.start = String(index);
        open.setAttribute('aria-label', loan.title + ' verlängern');
      }
      copy.append(actions);
    }
    item.append(art, copy);
    return item;
  }

  async _requestRenewal(loan) {
    const revision = checkoutRevision(loan);
    let status;
    try {
      const response = await this._hass.callWS({
        type: 'giessen_bibliothek/renew_checkout',
        ...(loan.entryId ? {entry_id: loan.entryId} : {}),
        issue_id: loan.issue_id,
        expected_due: loan.due,
        expected_renewals_left: loan.renewals_left
      });
      status = Object.hasOwn(responseMessages, response?.status) ? response.status : 'unconfirmed';
    } catch (error) {
      status = error?.code === 'unauthorized' ? 'auth' : 'unconfirmed';
    }
    if (['renewed', 'unconfirmed', 'changed'].includes(status)) this._blockedRevision.add(revision);
    return status;
  }

  async _renewSelected(loans) {
    if (this._pending) return;
    this._pending = 'batch';
    this._batchConfirm = false;
    this._confirmation = null;
    this._message('Verlängerungen werden geprüft …');
    this.render();
    const results = [];
    for (const loan of loans) {
      const revision = checkoutRevision(loan);
      const current = this._getLoans()?.find(item => checkoutRevision(item) === revision);
      const status = current && this._canRenew(current) ? await this._requestRenewal(current) : 'changed';
      this._selection.delete(revision);
      results.push(loan.title + ' · ' + responseMessages[status]);
    }
    this._pending = null;
    this._message(results.join(' / '));
    this.render();
  }

  async _renew(loan) {
    const revision = checkoutRevision(loan);
    if (this._pending || this._confirmation !== revision || !this._canRenew(loan) ||
        !this._getLoans()?.some(current => checkoutRevision(current) === revision)) return;
    this._pending = revision;
    this._confirmation = null;
    this._message('Verlängerung wird gesendet …');
    this.render();

    const status = await this._requestRenewal(loan);
    this._pending = null;
    this._message(loan.title + ' · ' + (Object.hasOwn(responseMessages, status)
      ? responseMessages[status] : responseMessages.unconfirmed), status === 'renewed');
    this.render();
  }
}

if (!customElements.get('said-library-loans')) {
  customElements.define('said-library-loans', SaidLibraryLoans);
}
