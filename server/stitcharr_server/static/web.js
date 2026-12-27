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
  if (!r.ok) throw Object.assign(new Error(r.status === 401 ? 'You’ve been signed out. Reload to sign in again.'
    : typeof data.detail === 'string' ? data.detail : 'That didn’t work.'), {status: r.status});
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
let kept = read(KEY), base = null, saved, syncing = false, due = Infinity, note = '';
if (user) {
  base = kept ? kept.base : WEB.state;
  if (kept) window.__applyState(kept.state);
} else if (kept) window.__applyState(kept.state);
saved = window.__collJSON;

function store() {
  try { localStorage.setItem(KEY, JSON.stringify({state: JSON.parse(window.__collJSON), base})); banner(''); }
  catch { banner('This browser won’t store data, so changes will be lost when you close it.'); }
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
    note = 'Synced at ' + new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) + '.';
  } catch (e) {
    note = 'Not synced yet: ' + (e.status ? e.message : 'the server can’t be reached.') + ' Changes are kept in this browser.';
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

const patterns = user ? {
  add: (file, brand) => api('POST', '/api/patterns?' + new URLSearchParams({name: file.name, brand}), file, true),
  list: () => api('GET', '/api/patterns'),
  open: id => api('GET', `/api/patterns/${id}`),
  page: async (id, n) => (await api('GET', `/api/patterns/${id}/pages/${n}`)).uri,
  remove: id => api('DELETE', `/api/patterns/${id}`),
  progress: (id, value) => api('PUT', `/api/patterns/${id}/progress`, value),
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
  if (f.size > 5e6) return window.__exportDone('That file is larger than 5 MB.', true);
  window.__importCSV((await f.text()).replace(/^\uFEFF/, ''));
}, () => window.__exportDone('Import cancelled.'));
const pdfInput = chooser('.pdf', async f => {
  window.__pdfDone('Reading the chart…');
  try {
    const meta = await patterns.add(f, el('pbr').value);
    window.__newPalette(meta.name, meta.threads);
    window.__library(await patterns.list());
    window.__chart(meta, {});
  } catch (e) { window.__pdfDone(e.message, true); }
}, () => window.__pdfDone('Cancelled.'));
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
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'That PDF can’t be made.');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  a.download = name.replace(/[^\p{L}\p{N} .()-]/gu, '_') + ' (substitutes).pdf';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  window.__pdfDone('PDF downloaded.');
}

// ---------- account ----------
async function account({op, provider}) {
  try {
    if (op === 'signin') { location.href = '/auth/' + encodeURIComponent(provider); }
    else if (op === 'sync') await sync();
    else if (op === 'signout') {
      await sync();
      await api('POST', '/api/logout');
      if (note.startsWith('Synced')) localStorage.removeItem(KEY);  // nothing left that the account lacks
      location.reload();
    } else if (op === 'delete') {
      const name = prompt('This deletes your account, stash and patterns from the server for good. Type your username to confirm:');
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
    catch (e) { if (e.status === 404) savedProg[id] = text; else banner('Progress not saved yet: ' + e.message); }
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
    window.__exportDone('Downloaded ' + a.download + '.');
  }
  window.__importReq = 0;
  if (window.__chartCmd) { const c = JSON.parse(window.__chartCmd); window.__chartCmd = ''; chart(c); }
  if (window.__accountCmd) { const c = JSON.parse(window.__accountCmd); window.__accountCmd = ''; account(c); }
  if (Date.now() >= due) sync();
  saveProgress();
}
addEventListener('pagehide', () => { if (window.__collJSON !== saved) store(); });
document.addEventListener('visibilitychange', () => { if (user) sync(); });

// ---------- friends ----------
// The person's picture over their initial; if they have none, the picture removes itself.
let pictureVersion = 0;
function face(name) {
  return `<span class="face" aria-hidden="true">${esc(name[0].toUpperCase())}<img alt="" src="/api/users/${encodeURIComponent(name)}/picture?v=${pictureVersion}" data-face></span>`;
}
addEventListener('error', e => { if (e.target.dataset && 'face' in e.target.dataset) e.target.remove(); }, true);
// Shrunk here to a small square, so a phone photo never leaves the browser at full size.
async function shrink(file) {
  const image = await createImageBitmap(file), side = Math.min(image.width, image.height);
  const canvas = Object.assign(document.createElement('canvas'), {width: 160, height: 160});
  canvas.getContext('2d').drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, 160, 160);
  return new Promise(done => canvas.toBlob(done, 'image/jpeg', .85));
}
document.querySelector('[data-tab=account]').insertAdjacentHTML('beforebegin',
  '<a class="tab-item" data-tab="friends" role="tab" tabindex="0" aria-controls="p-friends" aria-selected="false"><span class="icon icon-person"></span><span class="tab-label">Friends</span><span class="fr-badge" id="frbadge" hidden></span></a>');
el('p-account').insertAdjacentHTML('beforebegin', `<div class="page" id="p-friends" role="tabpanel">` + (user ? `
 <div id="frerr" class="err" role="alert" hidden></div>
 <div id="frreq"></div>
 <div class="hd">Who has a thread?</div>
 <form class="pad" id="frfind"><input type="text" id="frq" aria-label="Thread to look for" placeholder="dmc 310" autocomplete="off"><button class="btn btn-primary btn-block">Ask around</button></form>
 <div id="frfound"></div>
 <div class="pad"><button class="btn btn-outlined btn-block" id="frmissing">Find what my palettes are missing</button></div>
 <div id="frmiss"></div>
 <div class="hd">Invite a friend</div>
 <div class="pad"><button class="btn btn-primary btn-block" id="frinvite">Make an invite link</button>
  <div id="frlinkbox" hidden><input type="text" id="frlink" aria-label="Invite link" readonly><button class="btn btn-outlined btn-block" id="frcopy">Copy link</button><div class="note">Send it to one friend. It works once, for two weeks.</div></div></div>
 <div class="hd">Friends</div>
 <form class="pad" id="fradd"><input type="text" id="frname" aria-label="Friend’s username" placeholder="Friend’s username" autocomplete="off"><button class="btn btn-primary btn-block">Send friend request</button></form>
 <div id="frsent" class="note"></div>
 <div id="frlist"></div>
 <div id="frstash"></div>
 <div id="frsuggest"></div>
 <div class="note">Your username is <b>${esc(user)}</b>. Friends see which threads you have and how many skeins, never your boxes or patterns.</div>`
 : `<div class="note">Friends need an account, so there’s somewhere to find each other. Everything else works without one.</div>
 <div class="pad"><button class="btn btn-primary btn-block" id="frjoin">Sign in</button></div>`) + `</div>`);
// Who you are and what others see, under the sign-in and sync controls every copy of Stitcharr has.
if (user) el('p-settings').insertAdjacentHTML('beforebegin', `
 <div id="seterr" class="err" role="alert" hidden></div>
 <div class="hd">Profile</div>
 <div class="row">${face(user)}<div class="t"><b>Picture</b><small>Shown to anyone signed in.</small></div><button class="mini" id="frpic">Choose</button><button class="mini" id="frnopic">Remove</button></div>
 <form class="pad" id="setname"><label for="setuser">Username (friends find you by it)</label><input type="text" id="setuser" value="${esc(user)}" maxlength="20" autocomplete="off" autocapitalize="none"><button class="btn btn-primary btn-block">Save username</button></form>
 <div class="hd">Privacy</div>
 <div class="src"><label class="set-check"><input type="checkbox" id="setsuggest" disabled> Suggest me to other people</label>
  <label class="set-check"><input type="checkbox" id="setshare" disabled> Let friends see my stash</label>
  <small>Friends never see your boxes or patterns. Stitcharr doesn’t collect your email address.</small></div>`);
el('p-sources').querySelectorAll('.src').forEach(s => s.childNodes.forEach(n => {
  if (n.nodeType === 3) n.textContent = n.textContent.replace('read on your computer', 'read on the Stitcharr server');
}));
showAccount();

function friends() {
  const named = k => { const [b, c] = k.split('|'); const t = find(b, c); return {t, label: bn(b) + ' ' + (t ? t.c : c)}; };
  const row = (k, small, buttons) => { const {t, label} = named(k);
    return `<div class="row"><span class="sw" style="background:${t ? bg(t) : '#888'}"></span><div class="t"><b>${esc(label)}</b><small>${small}</small></div>${buttons}</div>`; };
  const button = (act, text, data = {}) => `<button class="mini" data-act="${act}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' ')}>${esc(text)}</button>`;
  const oops = e => { const b = el('frerr'); b.textContent = e ? e.message : ''; b.hidden = !e; if (e) b.scrollIntoView({block: 'nearest'}); };

  const person = (name, buttons) => `<div class="row">${face(name)}<div class="t"><b>${esc(name)}</b></div>${buttons}</div>`;
  const friend = (name, buttons) => `<div class="row"><button class="fr-who" data-act="stash" data-user="${esc(name)}" aria-label="Show ${esc(name)}’s stash">${face(name)}<b>${esc(name)}</b></button>${buttons}</div>`;
  // A friend's stash as colours, grouped by family and shaded light to dark. Tapping a shade asks for it.
  function stashView(name, theirs) {
    const all = Object.entries(theirs).map(([k, qty]) => ({k, qty, ...named(k)}));
    const groups = new Map([...FAM, 'Not in the colour data'].map(f => [f, []]));
    all.forEach(x => groups.get(!x.t ? 'Not in the colour data' : family(x.t.h)).push(x));
    const skeins = all.reduce((n, x) => n + x.qty, 0), many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
    const shade = x => `<button class="fr-shade" data-act="ask" data-to="${esc(name)}" data-thread="${esc(x.k)}" title="${esc(x.label + (x.t ? ' · ' + x.t.n : ''))}" aria-label="Ask for ${esc(x.label)}, ${many(x.qty, 'skein')}"><span style="background:${x.t ? bg(x.t) : '#888'}"></span><small>${esc(x.label)}${x.qty > 1 ? ' ×' + x.qty : ''}</small></button>`;
    return `<div class="hd">${esc(name)}’s stash · ${many(all.length, 'thread')}, ${many(skeins, 'skein')}</div>` +
      (all.length ? '<div class="note">Tap a shade to ask for a skein.</div>' : '<div class="note">Nothing in it yet.</div>') +
      [...groups].filter(([, list]) => list.length).map(([family_, list]) => {
        list.sort((a, z) => (a.t && z.t ? hsl(z.t.h).l - hsl(a.t.h).l : 0));
        return `<div class="fr-fam">${esc(family_)}</div><div class="fr-shades">${list.map(shade).join('')}</div>`;
      }).join('');
  }
  const pictureInput = chooser('image/jpeg,image/png', async file => {
    try { await api('PUT', '/api/me/picture', await shrink(file), true); pictureVersion = Date.now(); redraw(); }
    catch (e) { oops(e); }
  }, () => {});
  function redraw() {
    const mine = el('frpic').closest('.row').querySelector('.face');
    mine.outerHTML = face(user);
    refresh().catch(oops);
  }
  el('frpic').onclick = () => pictureInput.click();
  el('frnopic').onclick = async () => { await api('DELETE', '/api/me/picture').catch(oops); pictureVersion = Date.now(); redraw(); };
  const setErr = e => { el('seterr').textContent = e ? e.message : ''; el('seterr').hidden = !e; };
  el('setname').onsubmit = async e => {
    e.preventDefault(); setErr();
    const name = el('setuser').value.trim().toLowerCase();
    if (!name || name === user) return;
    try {
      const answer = await api('POST', '/api/me/name', {username: name});
      const data = localStorage.getItem(KEY);
      if (data) { localStorage.setItem('stitcharr.user.' + answer.username, data); localStorage.removeItem(KEY); }
      location.reload();
    } catch (x) { setErr(x); }
  };
  el('cexport').insertAdjacentHTML('afterend', '<button class="mini" id="cask">Ask a friend</button>');
  document.body.insertAdjacentHTML('beforeend', `<dialog id="pick" aria-labelledby="picktitle"><h2 id="picktitle">Ask a friend to pick threads</h2>
   <form id="pickform"><label class="set-check"><input type="radio" name="what" value="missing" checked> <span id="pickmissing"></span></label>
   <label class="set-check"><input type="radio" name="what" value="all"> <span id="pickall"></span></label>
   <label for="pickto">Friend</label><select id="pickto"></select><p id="pickhas" class="note" role="status"></p>
   <label for="picknote">Message (optional)</label><input type="text" id="picknote" maxlength="150" autocomplete="off">
   <button class="btn btn-primary btn-block" id="picksend">Send</button><button type="button" class="btn btn-outlined btn-block" id="pickclose">Close</button></form></dialog>`);
  let pattern = null, holders = {};
  const wanted = () => pattern.rows.map(r => r.k).filter(k => document.querySelector('[name=what]:checked').value === 'all' || !have(k));
  const howMany = () => {
    const list = [...new Set(wanted())], name = el('pickto').value;
    const has = list.filter(k => (holders[k] || []).some(f => f.username === name)).length;
    el('pickhas').textContent = !name ? 'Add a friend on the Friends tab first.' : !list.length ? 'You already have every thread.' : `${name} has ${has} of these ${list.length}.`;
    el('picksend').disabled = !name || !list.length;
  };
  el('cask').onclick = async () => {
    try {
      pattern = window.__patternThreads();
      const keys = [...new Set(pattern.rows.map(r => r.k))];
      const [f, found] = await Promise.all([api('GET', '/api/friends'), api('GET', '/api/lookup?threads=' + encodeURIComponent(keys.join(',')))]);
      holders = found;
      el('pickto').innerHTML = f.friends.map(n => `<option>${esc(n)}</option>`).join('');
      el('pickmissing').textContent = `The ${keys.filter(k => !have(k)).length} I’m missing`;
      el('pickall').textContent = `All ${keys.length} for this pattern`;
      howMany(); el('pick').showModal();
    } catch (e) { banner(e.message); }
  };
  el('pickform').onchange = howMany;
  el('pickclose').onclick = () => el('pick').close();
  el('pickform').onsubmit = async e => {
    e.preventDefault();
    try {
      await api('POST', '/api/requests/pick', {to: el('pickto').value, threads: [...new Set(wanted())],
        note: ('For ' + pattern.name + (el('picknote').value ? ': ' + el('picknote').value : '')).slice(0, 200)});
      el('pick').close(); el('picknote').value = ''; window.__pdfDone('Asked. Their answers show on the Friends tab.'); await refresh();
    } catch (x) { el('pickhas').textContent = x.message; }
  };
  const boxes = [el('setsuggest'), el('setshare')];
  api('GET', '/api/me/privacy').then(p => {
    boxes[0].checked = p.suggestable; boxes[1].checked = p.share_stash;
    boxes.forEach(b => { b.disabled = false; });
  }).catch(setErr);
  boxes.forEach(b => { b.onchange = async () => {
    setErr();
    try { await api('PUT', '/api/me/privacy', {suggestable: boxes[0].checked, share_stash: boxes[1].checked}); }
    catch (x) { b.checked = !b.checked; setErr(x); }
  }; });
  el('frinvite').onclick = async () => {
    try { el('frlink').value = (await api('POST', '/api/invites')).url; el('frlinkbox').hidden = false; el('frlink').select(); }
    catch (e) { oops(e); }
  };
  el('frcopy').onclick = async () => {
    el('frlink').select();
    try { await navigator.clipboard.writeText(el('frlink').value); el('frcopy').textContent = 'Copied'; }
    catch { el('frcopy').textContent = 'Press copy on your keyboard'; }
  };

  async function refresh() {
    const [f, r, others] = await Promise.all([api('GET', '/api/friends'), api('GET', '/api/requests'), api('GET', '/api/suggested')]);
    el('frsuggest').innerHTML = others.length ? '<div class="hd">Suggested friends</div>' + others.map(u => person(u, button('suggest', 'Add', {user: u}))).join('') : '';
    const waiting = r.incoming.filter(x => x.status === 'open');
    const count = waiting.length + f.incoming.length;
    el('frbadge').textContent = count; el('frbadge').hidden = !count;
    el('frreq').innerHTML =
      (f.incoming.length ? '<div class="hd">Friend requests</div>' + f.incoming.map(u => person(u, button('befriend', 'Accept', {user: u}) + button('unfriend', 'Ignore', {user: u}))).join('') : '') +
      (waiting.length ? '<div class="hd">Friends asking you for skeins</div>' + waiting.map(x => row(x.thread, `${esc(x.username)} asks for ${x.qty}${x.note ? ': ' + esc(x.note) : ''}<br>${!have(x.thread) ? 'Not in your stash' : st.loc[x.thread] ? 'Yours is at ' + esc(locCode(x.thread)) : 'In your stash'}`, button('accept', 'Yes', {id: x.id}) + button('decline', 'No', {id: x.id}))).join('') : '') +
      (r.outgoing.length ? '<div class="hd">You asked for</div>' + r.outgoing.slice(0, 20).map(x => row(x.thread, `${x.qty} from ${esc(x.username)}: ${x.status === 'open' ? 'waiting' : x.status}`, x.status === 'open' ? button('cancel', 'Cancel', {id: x.id}) : '')).join('') : '');
    el('frsent').textContent = f.sent.length ? 'Waiting for: ' + f.sent.join(', ') : '';
    el('frlist').innerHTML = f.friends.length ? f.friends.map(u => friend(u, button('unfriend', 'Remove', {user: u}))).join('') : '<div class="note">No friends yet.</div>';
  }

  async function who(keys, into) {
    const found = await api('GET', '/api/lookup?threads=' + encodeURIComponent(keys.join(',')));
    el(into).innerHTML = keys.map(k => { const have = found[k] || [];
      if (!have.length) return row(k, 'None of your friends has it', '');
      const asks = have.map(h => button('ask', 'Ask ' + h.username, {to: h.username, thread: k})).join('') +
        (have.length > 1 ? button('ask', 'Ask all ' + have.length, {to: have.map(h => h.username).join(','), thread: k}) : '');
      return row(k, have.map(h => `${esc(h.username)} has ${h.qty}`).join(', '), asks); }).join('');
  }

  el('frfind').onsubmit = async e => {
    e.preventDefault(); oops();
    const m = el('frq').value.trim().toLowerCase().match(/^(dmc|anchor|cosmo|madeira)?\s*(.+)$/);
    const all = !m ? [] : m[1] ? [find(m[1], m[2])].filter(Boolean) : findAll(m[2]);
    if (!all.length) return oops(new Error('No thread with that number.'));
    await who(all.map(key), 'frfound').catch(oops);
  };
  el('frmissing').onclick = async () => {
    oops();
    const missing = new Set();
    st.patterns.forEach(p => parsePattern(p.text, p.brand || 'dmc').found.forEach(t => { if (!have(key(t))) missing.add(key(t)); }));
    if (!missing.size) el('frmiss').innerHTML = '<div class="note">You have every thread in your saved palettes.</div>';
    else await who([...missing], 'frmiss').catch(oops);
  };
  el('fradd').onsubmit = async e => {
    e.preventDefault(); oops();
    const username = el('frname').value.trim();
    if (!username) return;
    try { await api('POST', '/api/friends', {username}); el('frname').value = ''; await refresh();
      if (!el('frsent').textContent) el('frsent').textContent = 'Sent, if there is an account by that name.'; } catch (x) { oops(x); }
  };
  el('p-friends').addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const {act, user: who_, id, to, thread} = b.dataset;
    oops();
    try {
      if (act === 'suggest') await api('POST', '/api/friends', {username: who_});
      else if (act === 'befriend') await api('POST', `/api/friends/${encodeURIComponent(who_)}/accept`);
      else if (act === 'unfriend') { if (!confirm(`Remove ${who_}?`)) return; await api('DELETE', `/api/friends/${encodeURIComponent(who_)}`); el('frstash').innerHTML = ''; }
      else if (act === 'stash') {
        const theirs = await api('GET', `/api/friends/${encodeURIComponent(who_)}/stash`);
        el('frstash').innerHTML = stashView(who_, theirs);
        el('frstash').scrollIntoView({block: 'start'});
        return;
      } else if (act === 'ask') {
        const message = prompt(`Ask for ${named(thread).label}. Add a message if you like:`, '');
        if (message === null) return;
        await api('POST', '/api/requests', {to: to.split(','), thread, qty: 1, note: message.slice(0, 200)});
        (b.querySelector('small') || b).textContent = 'Asked'; b.disabled = true;
      } else await api('POST', `/api/requests/${id}/${act}`);
      await refresh();
    } catch (x) { oops(x); }
  });
  document.querySelector('[data-tab=friends]').addEventListener('click', () => sync().then(refresh).catch(oops));
  refresh().catch(oops);
  setInterval(() => { if (document.visibilityState === 'visible') refresh().catch(() => {}); }, 60000);
}

// ---------- anonymous telemetry ----------
// Which screens get used, and the colours people give threads. No account or identifier goes with it.
const TELE = 'stitcharr.telemetry';
const declined = () => localStorage.getItem(TELE) === 'off' || navigator.doNotTrack === '1' || navigator.globalPrivacyControl === true;
function report(events, shades) {
  if (declined()) return;
  api('POST', '/api/telemetry', {events, shades}).catch(() => {});
}
let told = new Set(read(TELE + '.sent') || []);
function reportShades() {
  if (declined()) return;
  const fresh = (JSON.parse(window.__collJSON).custom || []).filter(c => !told.has(JSON.stringify(c)));
  if (!fresh.length) return;
  fresh.forEach(c => told.add(JSON.stringify(c)));
  localStorage.setItem(TELE + '.sent', JSON.stringify([...told].slice(-500)));
  report([], fresh);
}
setInterval(reportShades, 5000);
document.querySelector('.bar-tab').addEventListener('click', e => {
  const tab = e.target.closest('.tab-item');
  if (tab) report(['tab:' + tab.dataset.tab], []);
});
el('ppdf').addEventListener('click', () => report(['pdf'], []));
el('p-settings').insertAdjacentHTML('beforeend', `<div class="hd">Telemetry</div>
 <div class="src"><label class="set-check"><input type="checkbox" id="settele"> Share anonymous usage and my own thread colours</label>
  <small>Counts of which screens are opened, and the numbers, names and colours you add under “Your own threads”. No account, cookie or address is saved with them.</small></div>`);
el('settele').checked = !declined();
el('settele').onchange = e => { localStorage.setItem(TELE, e.target.checked ? 'on' : 'off'); };
report(['visit'], []);

// ---------- feedback ----------
// A button on every screen. It sends what the person typed, plus only the details they can see in the form.
const errors = [];
addEventListener('error', e => { if (e.message) errors.push(String(e.message).slice(0, 80)); });
addEventListener('unhandledrejection', e => errors.push(String(e.reason && e.reason.message || e.reason).slice(0, 80)));
function details() {
  const state = JSON.parse(window.__collJSON);
  return {screen: document.querySelector('.tab-item.active').dataset.tab, window: innerWidth + '×' + innerHeight,
    browser: navigator.userAgent, theme: state.theme, signed_in: user ? 'yes' : 'no',
    threads: state.items.length, palettes: state.patterns.length, errors: errors.slice(-3).join(' | ') || 'none'};
}
document.body.insertAdjacentHTML('beforeend', `<button type="button" id="fbopen">Feedback</button>
 <dialog id="fb" aria-labelledby="fbtitle"><form id="fbform">
  <h2 id="fbtitle">Leave feedback</h2>
  <label for="fbtext">What happened, or what would help?</label><textarea id="fbtext" rows="5" maxlength="2000" required></textarea>
  <label for="fbcontact">How to reach you (optional)</label><input type="text" id="fbcontact" maxlength="100" autocomplete="off">
  <label class="set-check"><input type="checkbox" id="fbattach" checked> Attach details about this screen</label>
  <details><summary>What gets attached</summary><pre id="fbdetails"></pre></details>
  <p><small>Goes to the person who runs Stitcharr. Your stash, username and email aren’t attached. Please don’t include passwords.</small></p>
  <p id="fbmsg" role="status"></p>
  <button class="btn btn-primary btn-block" id="fbsend">Send</button>
  <button type="button" class="btn btn-outlined btn-block" id="fbclose">Close</button>
 </form></dialog>`);
let attached = {};
el('fbopen').onclick = () => {
  attached = details();
  el('fbdetails').textContent = Object.entries(attached).map(([k, v]) => k.replace('_', ' ') + ': ' + v).join('\n');
  el('fbmsg').textContent = ''; el('fbsend').disabled = false;
  el('fb').showModal();
};
el('fbclose').onclick = () => el('fb').close();
el('fbform').onsubmit = async e => {
  e.preventDefault();
  if (!el('fbtext').value.trim()) return;
  el('fbsend').disabled = true;
  try {
    await api('POST', '/api/feedback', {message: el('fbtext').value, contact: el('fbcontact').value,
      details: el('fbattach').checked ? attached : {}});
    el('fbtext').value = ''; el('fbmsg').textContent = 'Thank you. Your feedback was sent.';
  } catch (x) { el('fbmsg').textContent = x.message; el('fbsend').disabled = false; }  // what was typed stays
};

(async () => {
  try {
    if (user) { friends(); await bringGuest(); due = 0; }
    else { el('frjoin').onclick = () => { document.querySelector('[data-tab=account]').click(); }; window.__library(await guestList()); }
  } catch (e) { banner(e.message); }
  if (location.search.includes('signin=failed')) { note = 'Sign-in didn’t finish. Try again.'; showAccount(); document.querySelector('[data-tab=account]').click(); }
  setInterval(tick, 250);
})();
})();
