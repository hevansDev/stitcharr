// The web app: does in the browser what the desktop app does around the page, then adds Friends.
(() => {
const WEB = window.__WEB__;
const el = id => document.getElementById(id);

async function api(method, url, body, raw) {
  const headers = {'X-Stitcharr': '1'};
  if (body !== undefined && !raw) headers['Content-Type'] = 'application/json';
  const r = await fetch(url, {method, headers, body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    keepalive: method === 'PUT' && !raw && JSON.stringify(body).length < 60000});
  if (r.status === 401) { location.reload(); throw new Error('Signed out'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : 'That didn’t work.'), {status: r.status});
  return data;
}

function banner(text) {
  let b = el('webmsg');
  if (!b) { b = document.body.appendChild(document.createElement('div')); b.id = 'webmsg'; b.setAttribute('role', 'alert'); }
  b.textContent = text; b.hidden = !text;
}

// ---------- saving ----------
let rev = WEB.rev, savedColl = window.__collJSON, saving = false, stale = false;
const savedProg = {};
async function save() {
  if (saving || stale) return;
  saving = true;
  try {
    const raw = window.__collJSON;
    if (raw !== savedColl) {
      rev = (await api('PUT', '/api/collection', {rev, state: JSON.parse(raw)})).rev;
      savedColl = raw;
    }
    for (const [id, value] of Object.entries(JSON.parse(window.__progJSON || '{}'))) {
      const text = JSON.stringify(value);
      if (savedProg[id] === text) continue;
      try { await api('PUT', `/api/patterns/${id}/progress`, value); }
      catch (e) { if (e.status !== 404) throw e; }  // the pattern was deleted: nothing to keep
      savedProg[id] = text;
    }
    banner('');
  } catch (e) {
    if (e.status === 409) { stale = true; banner('Your stash was changed on another device. Reload this page before changing anything else.'); }
    else banner('Not saved yet: ' + e.message + ' Trying again.');
  }
  saving = false;
}
addEventListener('pagehide', save);
addEventListener('beforeunload', e => { if (window.__collJSON !== savedColl) { save(); e.preventDefault(); } });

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
    const q = new URLSearchParams({name: f.name, brand: el('pbr').value});
    const meta = await api('POST', '/api/patterns?' + q, f, true);
    window.__newPalette(meta.name, meta.threads);
    window.__library(await api('GET', '/api/patterns'));
    window.__chart(meta, {});
  } catch (e) { window.__pdfDone(e.message, true); }
}, () => window.__pdfDone('Cancelled.'));
// A browser only opens a file chooser from the click itself, not from a later check.
el('timp').addEventListener('click', () => csvInput.click());
el('ppdf').addEventListener('click', () => pdfInput.click());

async function chart(command) {
  const {op, id, n} = command;
  try {
    if (op === 'open') { const p = await api('GET', `/api/patterns/${id}`); window.__chart(p.meta, p.progress); }
    else if (op === 'page') window.__chartPage(id, n, (await api('GET', `/api/patterns/${id}/pages/${n}`)).uri);
    else if (op === 'delete' || op === 'list') {
      if (op === 'delete') await api('DELETE', `/api/patterns/${id}`);
      window.__library(await api('GET', '/api/patterns'));
    }
  } catch (e) { window.__pdfDone(e.message, true); }
}

setInterval(() => {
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
  save();
}, 250);

// ---------- friends ----------
document.querySelector('[data-tab=sources]').insertAdjacentHTML('beforebegin',
  '<a class="tab-item" data-tab="friends" role="tab" tabindex="0" aria-controls="p-friends" aria-selected="false"><span class="icon icon-person"></span><span class="tab-label">Friends</span><span class="fr-badge" id="frbadge" hidden></span></a>');
el('p-sources').insertAdjacentHTML('beforebegin', `<div class="page" id="p-friends" role="tabpanel">
 <div id="frerr" class="err" role="alert" hidden></div>
 <div id="frreq"></div>
 <div class="hd">Who has a thread?</div>
 <form class="pad" id="frfind"><input type="text" id="frq" aria-label="Thread to look for" placeholder="dmc 310" autocomplete="off"><button class="btn btn-primary btn-block">Ask around</button></form>
 <div id="frfound"></div>
 <div class="pad"><button class="btn btn-outlined btn-block" id="frmissing">Find what my palettes are missing</button></div>
 <div id="frmiss"></div>
 <div class="hd">Friends</div>
 <form class="pad" id="fradd"><input type="text" id="frname" aria-label="Friend’s username" placeholder="Friend’s username" autocomplete="off"><button class="btn btn-primary btn-block">Send friend request</button></form>
 <div id="frsent" class="note"></div>
 <div id="frlist"></div>
 <div id="frstash"></div>
 <div class="hd">Account</div>
 <div class="pad">Signed in as <b>${esc(WEB.username)}</b>. Friends see which threads you have and how many skeins, never your boxes or patterns.
  <div style="margin-top:8px"><button class="mini" id="frout">Sign out</button> <button class="mini" id="frgone">Delete my account…</button></div></div>
</div>`);
el('p-sources').querySelectorAll('.src').forEach(s => s.childNodes.forEach(n => {
  if (n.nodeType === 3) n.textContent = n.textContent.replace('read on your computer', 'read on the Stitcharr server');
}));

const named = k => { const [b, c] = k.split('|'); const t = find(b, c); return {t, label: bn(b) + ' ' + (t ? t.c : c)}; };
const row = (k, small, buttons) => { const {t, label} = named(k);
  return `<div class="row"><span class="sw" style="background:${t ? t.h : '#888'}"></span><div class="t"><b>${esc(label)}</b><small>${small}</small></div>${buttons}</div>`; };
const button = (act, text, data = {}) => `<button class="mini" data-act="${act}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' ')}>${esc(text)}</button>`;
function oops(e) { const b = el('frerr'); b.textContent = e ? e.message : ''; b.hidden = !e; if (e) b.scrollIntoView({block: 'nearest'}); }

async function refresh() {
  const [f, r] = await Promise.all([api('GET', '/api/friends'), api('GET', '/api/requests')]);
  const waiting = r.incoming.filter(x => x.status === 'open');
  const count = waiting.length + f.incoming.length;
  el('frbadge').textContent = count; el('frbadge').hidden = !count;
  el('frreq').innerHTML =
    (f.incoming.length ? '<div class="hd">Friend requests</div>' + f.incoming.map(u => `<div class="row"><div class="t"><b>${esc(u)}</b></div>${button('befriend', 'Accept', {user: u})}${button('unfriend', 'Ignore', {user: u})}</div>`).join('') : '') +
    (waiting.length ? '<div class="hd">Friends asking you for skeins</div>' + waiting.map(x => row(x.thread, `${esc(x.username)} asks for ${x.qty}${x.note ? ': ' + esc(x.note) : ''}`, button('accept', 'Yes', {id: x.id}) + button('decline', 'No', {id: x.id}))).join('') : '') +
    (r.outgoing.length ? '<div class="hd">You asked for</div>' + r.outgoing.slice(0, 20).map(x => row(x.thread, `${x.qty} from ${esc(x.username)}: ${x.status === 'open' ? 'waiting' : x.status}`, x.status === 'open' ? button('cancel', 'Cancel', {id: x.id}) : '')).join('') : '');
  el('frsent').textContent = f.sent.length ? 'Waiting for: ' + f.sent.join(', ') : '';
  el('frlist').innerHTML = f.friends.length ? f.friends.map(u => `<div class="row"><div class="t"><b>${esc(u)}</b></div>${button('stash', 'See stash', {user: u})}${button('unfriend', 'Remove', {user: u})}</div>`).join('') : '<div class="note">No friends yet.</div>';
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
  const {act, user, id, to, thread} = b.dataset;
  oops();
  try {
    if (act === 'befriend') await api('POST', `/api/friends/${encodeURIComponent(user)}/accept`);
    else if (act === 'unfriend') { if (!confirm(`Remove ${user}?`)) return; await api('DELETE', `/api/friends/${encodeURIComponent(user)}`); el('frstash').innerHTML = ''; }
    else if (act === 'stash') {
      const theirs = await api('GET', `/api/friends/${encodeURIComponent(user)}/stash`);
      el('frstash').innerHTML = `<div class="hd">${esc(user)}’s threads (${Object.keys(theirs).length})</div>` +
        Object.keys(theirs).sort((a, z) => a.localeCompare(z, undefined, {numeric: true})).map(k =>
          row(k, theirs[k] + ' skein' + (theirs[k] === 1 ? '' : 's'), button('ask', 'Ask', {to: user, thread: k}))).join('');
      return;
    } else if (act === 'ask') {
      const note = prompt(`Ask for ${named(thread).label}. Add a message if you like:`, '');
      if (note === null) return;
      await api('POST', '/api/requests', {to: to.split(','), thread, qty: 1, note: note.slice(0, 200)});
      b.textContent = 'Asked'; b.disabled = true;
    } else await api('POST', `/api/requests/${id}/${act}`);
    await refresh();
  } catch (x) { oops(x); }
});
el('frout').onclick = async () => { await save(); await api('POST', '/api/logout'); location.reload(); };
el('frgone').onclick = async () => {
  const password = prompt('This deletes your account, stash and patterns for good. Type your password to confirm:');
  if (!password) return;
  try { await api('POST', '/api/me/delete', {password}); stale = true; savedColl = window.__collJSON; location.reload(); } catch (x) { oops(x); }
};
document.querySelector('[data-tab=friends]').addEventListener('click', () => refresh().catch(oops));
refresh().catch(oops);
setInterval(() => { if (document.visibilityState === 'visible') refresh().catch(() => {}); }, 60000);
})();
