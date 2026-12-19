/* Run with Node and jsdom installed (for example via NODE_PATH). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {JSDOM} = require('jsdom');

async function main() {
  const {window} = new JSDOM('', {runScripts: 'outside-only'});
  window.eval(fs.readFileSync(path.join(__dirname, '../dashboard/giessen-bibliothek-karte.js'), 'utf8'));
  const card = window.document.createElement('said-library-loans');
  window.document.body.append(card);
  card.setConfig({show_title: true});
  let request;
  let answer = {status: 'ok', hits: [{
    title: 'Findus <img>',
    author: 'Nordqvist',
    availability: 'Ausgeliehen',
    detail_url: 'https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-detail.pl?biblionumber=12',
    hold_url: 'https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-reserve.pl?biblionumber=12',
  }], url: 'https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-search.pl?q=Findus'};
  const hass = {
    connected: true,
    states: {'sensor.stadtbibliothek_ausleihen': {state: '0', attributes: {ausleihen: []}}},
    user: {is_admin: false},
    async callWS(message) { request = message; return answer; },
  };
  card.hass = hass;
  const root = card.shadowRoot;
  const catalog = root.querySelector('[data-panel="catalog"]');
  assert.equal(catalog.hidden, true);
  assert.match(root.querySelector('.summary').textContent, /keine Medien/);
  root.querySelector('[data-view="catalog"]').click();
  assert.equal(catalog.hidden, false);
  assert.equal(root.querySelector('[data-panel="loans"]').hidden, true);

  const search = root.querySelector('.catalog-search');
  const field = search.elements.namedItem('field');
  const input = search.elements.namedItem('query');
  input.value = '  Findus ';
  field.value = 'title';
  search.dispatchEvent(new window.Event('submit', {bubbles: true, cancelable: true}));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(request.type, 'giessen_bibliothek/catalog_search');
  assert.equal(request.query, 'Findus');
  assert.equal(request.field, 'title');
  assert.equal(root.querySelector('.catalog-hit a').textContent, 'Findus <img>');
  assert.equal(root.querySelector('.catalog-hit img'), null);
  const links = [...root.querySelectorAll('.catalog-hit a')];
  assert.equal(links.length, 2);
  assert.match(links[1].textContent, /1 €/);
  assert.match(links[1].href, /opac-reserve/);
  assert.equal(links[1].target, '_blank');
  card.hass = {...hass};
  assert.equal(input.value, '  Findus ');
  assert.equal(root.querySelectorAll('.catalog-hit').length, 1);

  answer.hits[0].hold_url = 'https://wrong.example/cgi-bin/koha/opac-reserve.pl?biblionumber=12';
  await card._searchCatalog();
  assert.equal(root.querySelectorAll('.catalog-hit a').length, 1);
  answer = {status: 'ok', hits: []};
  await card._searchCatalog();
  assert.match(root.querySelector('.catalog-status').textContent, /Keine Treffer/);
  answer = {status: 'unavailable'};
  await card._searchCatalog();
  assert.match(root.querySelector('.catalog-status').textContent, /nicht erreichbar/);
  assert.equal(search.querySelector('button').disabled, false);
  root.querySelector('[data-view="loans"]').click();
  assert.equal(catalog.hidden, true);
  assert.match(root.querySelector('.summary').textContent, /keine Medien/);
  console.log('Catalogue card interactions passed');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
