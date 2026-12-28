// The website: keeps data in this browser, or with an account on the server,
// and does what the desktop app does around the page.
(() => {
const WEB = window.__WEB__;
const user = WEB.username;
const el = id => document.getElementById(id);

async function api(method, url, body, raw) {
  const headers = {'X-Stitcharr': '1'};
  if (body !== undefined && !raw) headers['Content-Type'] = 'application/json';
  const r = await fetch(url, {method, headers, body: body === undefined ? undefined : raw ? body : JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(r.status === 401 ? t('error.signed_out_reload')
    : typeof data.detail === 'string' ? data.detail : t('error.did_not_work')), {status: r.status});
  return data;
}

function banner(text) {
  let b = el('webmsg');
  if (!b) { b = document.body.appendChild(document.createElement('div')); b.id = 'webmsg'; b.setAttribute('role', 'alert'); }
  b.textContent = text; b.hidden = !text;
}

// ---------- the stash ----------
const KEY = 'stitcharr.' + (user ? 'user.' + user : 'guest');
const read = key => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };
let kept = read(KEY), base = null, saved, syncing = false, due = Infinity, note = '', syncedNote;
if (user) {
  base = kept ? kept.base : WEB.state;
  if (kept) window.__applyState(kept.state);
} else if (kept) window.__applyState(kept.state);
saved = window.__collJSON;

function store() {
  try { localStorage.setItem(KEY, JSON.stringify({state: JSON.parse(window.__collJSON), base})); banner(''); }
  catch { banner(t('error.no_storage')); }
}
function showAccount() {
  window.__account({web: true, username: user, providers: WEB.providers, status: note});
}

// What was added here before signing in joins the account, once.
async function bringGuest() {
  const guest = read('stitcharr.guest');
  // Changes made here while signed out of this account go up first, so the merge below can't replace them.
  if (guest && kept) await sync();
  if (guest && (guest.state.items.length || guest.state.patterns.length)) {
    const answer = await api('POST', '/api/sync', {base: null, state: guest.state});
    window.__applyState(answer.state);
    base = answer.state; saved = window.__collJSON; store();
  }
  localStorage.removeItem('stitcharr.guest');
  for (const p of await idb.all()) {
    const meta = await api('POST', '/api/patterns?' + new URLSearchParams({name: p.meta.name + '.pdf', brand: p.brand}), p.pdf, true);
    await api('PUT', `/api/patterns/${meta.id}/progress`, p.progress || {});
    await idb.remove(p.id);
  }
  window.__library(await api('GET', '/api/patterns'));
}

// Patterns added or deleted, and stitching marked, on another device.
async function pullPatterns() {
  window.__library(await api('GET', '/api/patterns'));
  const id = window.__openPattern();
  if (!id || !had[id]) return;
  const {progress} = await api('GET', `/api/patterns/${id}`);
  // refused if something has been marked here since: that goes up and is merged instead
  if (JSON.stringify(progress) !== JSON.stringify(had[id]) && window.__chartProgress(id, progress, had[id])) had[id] = progress;
}

async function sync() {
  if (!user || syncing) return;
  syncing = true; due = Infinity;
  const sent = window.__collJSON;
  let wait = 30000;
  try {
    const answer = await api('POST', '/api/sync', {base, state: JSON.parse(sent)});
    if (answer.username !== user) location.reload();
    if (!answer.changed) base = answer.state;
    else if (window.__applyState(answer.state, sent)) base = answer.state;
    else { base = JSON.parse(sent); wait = 1000; }  // changed while we were away: merge again
    saved = window.__collJSON; store();
    await pullPatterns();
    note = syncedNote = t('account.synced_at', {time: new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})});
  } catch (e) {
    if (e.status === 401) banner(t('error.signed_out_account'));
    note = t('account.not_synced', {reason: e.status ? e.message : t('account.unreachable')});
  }
  syncing = false; due = Math.min(due, Date.now() + wait);
  showAccount();
}

// ---------- patterns without an account live in this browser ----------
const idb = (() => {
  let open;
  const run = (mode, work) => (open ||= new Promise((ok, no) => {
    const r = indexedDB.open('stitcharr', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('patterns', {keyPath: 'id'});
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  })).then(db => new Promise((ok, no) => {
    const t = db.transaction('patterns', mode), r = work(t.objectStore('patterns'));
    t.oncomplete = () => ok(r.result); t.onerror = () => no(t.error);
  }));
  return {all: () => run('readonly', s => s.getAll()), get: id => run('readonly', s => s.get(id)),
    put: p => run('readwrite', s => s.put(p)), remove: id => run('readwrite', s => s.delete(id))};
})();
function summary(p) {
  let total = 0, done = 0;
  p.meta.pages.forEach((page, n) => {
    const cells = new Set(page.cells.map(([c, r]) => c + ',' + r));
    total += cells.size;
    done += ((p.progress.done || {})[n] || []).filter(k => cells.has(k)).length;
  });
  return {id: p.id, name: p.meta.name, pages: p.meta.pages.length, threads: p.meta.threads.length, total, done};
}
const guestList = async () => (await idb.all()).sort((a, b) => b.id.localeCompare(a.id)).map(summary);

const had = {};  // what each pattern's stitching was when last agreed with the account
const patterns = user ? {
  add: (file, brand) => api('POST', '/api/patterns?' + new URLSearchParams({name: file.name, brand}), file, true),
  list: () => api('GET', '/api/patterns'),
  open: async id => { const p = await api('GET', `/api/patterns/${id}`); window.__chartProgress(id, p.progress, null); had[id] = p.progress; return p; },
  page: async (id, n) => (await api('GET', `/api/patterns/${id}/pages/${n}`)).uri,
  remove: id => api('DELETE', `/api/patterns/${id}`),
  progress: async (id, value) => {
    const {progress} = await api('POST', `/api/patterns/${id}/sync`, {base: had[id] || null, progress: value});
    had[id] = window.__chartProgress(id, progress, value) ? progress : value;
  },
} : {
  add: async (file, brand) => {
    const {meta, pages} = await api('POST', '/api/parse?' + new URLSearchParams({name: file.name, brand}), file, true);
    await idb.put({id: meta.id, meta, pages, progress: {}, brand, pdf: file});
    return meta;
  },
  list: guestList,
  open: async id => { const p = await idb.get(id); return {meta: p.meta, progress: p.progress}; },
  page: async (id, n) => (await idb.get(id)).pages[n],
  remove: id => idb.remove(id),
  progress: async (id, value) => { const p = await idb.get(id); if (p) await idb.put({...p, progress: value}); },
};

// ---------- files ----------
function chooser(accept, picked, cancelled) {
  const i = document.body.appendChild(document.createElement('input'));
  i.type = 'file'; i.accept = accept; i.hidden = true; i.id = 'web-' + accept.replace(/\W/g, '');
  i.onchange = () => { const f = i.files[0]; i.value = ''; if (f) picked(f); };
  i.addEventListener('cancel', cancelled);
  return i;
}
const csvInput = chooser('.csv,.txt', async f => {
  if (f.size > 5e6) return window.__exportDone(t('stash.file_too_large'), true);
  window.__importCSV((await f.text()).replace(/^\uFEFF/, ''));
}, () => window.__exportDone(t('stash.import_cancelled')));
const pdfInput = chooser('.pdf', async f => {
  window.__pdfDone(t('patterns.reading'));
  try {
    const meta = await patterns.add(f, el('pbr').value);
    window.__newPalette(meta.name, meta.threads);
    window.__library(await patterns.list());
    window.__chart(meta, {});
  } catch (e) { window.__pdfDone(e.message, true); }
}, () => window.__pdfDone(t('common.cancelled')));
// A browser only opens a file chooser from the click itself, not from a later check.
el('timp').addEventListener('click', () => csvInput.click());
el('ppdf').addEventListener('click', () => pdfInput.click());

async function chart(command) {
  const {op, id, n} = command;
  const lastExport = JSON.stringify(command);
  try {
    if (op === 'export') { await savePdf(JSON.parse(lastExport)); }
    else if (op === 'open') { const p = await patterns.open(id); window.__chart(p.meta, p.progress); }
    else if (op === 'page') window.__chartPage(id, n, await patterns.page(id, n));
    else if (op === 'delete' || op === 'list') {
      if (op === 'delete') await patterns.remove(id);
      window.__library(await patterns.list());
    }
  } catch (e) { window.__pdfDone(e.message, true); }
}

async function savePdf({id, name, rows}) {
  const head = JSON.stringify({id, name, rows}) + '\n';
  const mine = user ? null : await idb.get(id);
  const r = await fetch('/api/export', {method: 'POST', headers: {'X-Stitcharr': '1'}, body: new Blob(user ? [head] : [head, mine.pdf])});
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || t('error.pdf_not_made'));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  a.download = name.replace(/[^\p{L}\p{N} .()-]/gu, '_') + ' (substitutes).pdf';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  window.__pdfDone(t('patterns.downloaded'));
}

// ---------- account ----------
async function account({op, provider}) {
  try {
    if (op === 'signin') { location.href = '/auth/' + encodeURIComponent(provider); }
    else if (op === 'sync') await sync();
    else if (op === 'signout') {
      await sync();
      await api('POST', '/api/logout');
      if (note === syncedNote) localStorage.removeItem(KEY);  // nothing left that the account lacks
      location.reload();
    } else if (op === 'delete') {
      const name = await social.ask(t('account.delete_web'), true);
      if (!name) return;
      await api('POST', '/api/me/delete', {username: name});
      localStorage.removeItem(KEY);
      location.reload();
    }
  } catch (e) { note = e.message; showAccount(); }
}

// ---------- the loop ----------
const savedProg = {};
let progressing = false;
async function saveProgress() {
  if (progressing) return;
  progressing = true;
  for (const [id, value] of Object.entries(JSON.parse(window.__progJSON || '{}'))) {
    const text = JSON.stringify(value);
    if (savedProg[id] === text) continue;
    try { await patterns.progress(id, value); savedProg[id] = text; }
    catch (e) { if (e.status === 404) savedProg[id] = text; else banner(t('error.progress', {reason: e.message})); }
  }
  progressing = false;
}
function tick() {
  if (window.__collJSON !== saved) { saved = window.__collJSON; store(); if (user) due = Math.min(due, Date.now() + 1500); }
  if (window.__csvReq) {
    window.__csvReq = 0;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['\uFEFF' + window.__csv], {type: 'text/csv'}));
    a.download = window.__csvName || 'stitcharr-stash.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    window.__exportDone(t('stash.downloaded', {name: a.download}));
  }
  window.__importReq = 0;
  if (window.__chartCmd) { const c = JSON.parse(window.__chartCmd); window.__chartCmd = ''; chart(c); }
  if (window.__accountCmd) { const c = JSON.parse(window.__accountCmd); window.__accountCmd = ''; account(c); }
  if (Date.now() >= due) sync();
  saveProgress();
}
addEventListener('pagehide', () => { if (window.__collJSON !== saved) store(); });
document.addEventListener('visibilitychange', () => { if (user) sync(); });

// ---------- friends, profile, telemetry and feedback ----------
const shared = () => window.__social({
  web: true, user, api, banner, sync,
  loadFace: (img, name, version) => { img.src = `/api/users/${encodeURIComponent(name)}/picture?v=${version}`; },
  pickPicture: done => {
    const pick = chooser('image/jpeg,image/png', file => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsDataURL(file); }, () => {});
    pick.click();
  },
  renamed: name => {
    const data = localStorage.getItem(KEY);
    if (data) { localStorage.setItem('stitcharr.user.' + name, data); localStorage.removeItem(KEY); }
    location.reload();
  },
});
el('pdftext').textContent = t('about.pdf_text_web');
showAccount();
let social;

(async () => {
  try {
    social = shared();
    if (user) { await bringGuest(); due = 0; }
    else window.__library(await guestList());
  } catch (e) { banner(e.message); }
  if (location.search.includes('signin=failed')) { note = t('account.sign_in_failed'); showAccount(); document.querySelector('[data-tab=account]').click(); }
  setInterval(tick, 250);
})();
})();
