// SPDX-License-Identifier: GPL-3.0-only
// Copyright (c) 2026 Hugh Evans
// What the website and the apps share beyond the stash itself: friends, profile and privacy,
// telemetry and feedback. `env` says how to reach the server from wherever this is running.
window.__social = env => {
const {api, user, banner} = env;
const el = id => document.getElementById(id);
// Android's web view has no browser storage for the app's page, and touching it throws: remember in memory there.
const memory = {};
const kept = {
  get: key => { try { return localStorage.getItem(key); } catch { return memory[key] ?? null; } },
  set: (key, value) => { try { localStorage.setItem(key, value); } catch { memory[key] = value; } },
};
const read = key => { try { return JSON.parse(kept.get(key)); } catch { return null; } };

// Our own questions: a web view inside an app doesn't show the browser's prompt or confirm.
function ask(question, typed) {
  document.body.insertAdjacentHTML('beforeend', `<dialog class="ask"><form method="dialog"><p></p>${typed ? `<input type="text" maxlength="200" aria-label="${t('common.your_answer')}" autocomplete="off">` : ''}
    <button class="btn btn-primary btn-block" value="yes">${typed ? t('common.send') : t('common.yes')}</button><button class="btn btn-outlined btn-block" value="no">${t('common.cancel')}</button></form></dialog>`);
  const box = document.body.lastElementChild;
  box.querySelector('p').textContent = question;
  box.showModal();
  return new Promise(done => box.addEventListener('close', () => {
    const answer = box.returnValue === 'yes' ? (typed ? box.querySelector('input').value : '') : null;
    box.remove(); done(answer);
  }));
}

// ---------- friends ----------
// The person's picture over their initial; if they have none, the picture removes itself.
let pictureVersion = 0;
function face(name) {
  return `<span class="face" aria-hidden="true">${esc(name[0].toUpperCase())}<img alt="" data-face="${esc(name)}"></span>`;
}
addEventListener('error', e => { if (e.target.dataset && 'face' in e.target.dataset) e.target.remove(); }, true);
new MutationObserver(() => document.querySelectorAll('img[data-face]:not([data-loaded])').forEach(img => {
  img.dataset.loaded = '1';
  env.loadFace(img, img.dataset.face, pictureVersion);
})).observe(document.body, {childList: true, subtree: true});
// Shrunk here to a small square, so a phone photo never leaves the device at full size.
async function shrink(url) {
  const image = new Image();
  await new Promise((ok, no) => { image.onload = ok; image.onerror = () => no(new Error(t('friends.picture_unreadable'))); image.src = url; });
  const side = Math.min(image.width, image.height);
  const canvas = Object.assign(document.createElement('canvas'), {width: 160, height: 160});
  canvas.getContext('2d').drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, 160, 160);
  return new Promise(done => canvas.toBlob(done, 'image/jpeg', .85));
}
document.querySelector('[data-tab=account]').insertAdjacentHTML('beforebegin',
  `<a class="tab-item" data-tab="friends" role="tab" tabindex="0" aria-controls="p-friends" aria-selected="false"><span class="ico ico-friends"></span><span class="tab-label">${t('tab.friends')}</span><span class="fr-badge" id="frbadge" hidden></span></a>`);
el('p-account').insertAdjacentHTML('beforebegin', `<div class="page" id="p-friends" role="tabpanel">` + (user ? `
 <div id="frerr" class="err" role="alert" hidden></div>
 <div id="frreq"></div>
 <div class="hd">${t('friends.who_has')}</div>
 <form class="pad" id="frfind"><input type="text" id="frq" aria-label="${t('friends.look_for')}" placeholder="${t('friends.look_for_placeholder')}" autocomplete="off"><button class="btn btn-primary btn-block">${t('friends.ask_around')}</button></form>
 <div id="frfound"></div>
 <div class="pad"><button class="btn btn-outlined btn-block" id="frmissing">${t('friends.find_missing')}</button></div>
 <div id="frmiss"></div>
 <div class="hd">${t('friends.invite')}</div>
 <div class="pad"><button class="btn btn-primary btn-block" id="frinvite">${t('friends.make_link')}</button>
  <div id="frlinkbox" hidden><input type="text" id="frlink" aria-label="${t('friends.invite_link')}" readonly><button class="btn btn-outlined btn-block" id="frcopy">${t('friends.copy_link')}</button><div class="note">${t('friends.link_help')}</div></div></div>
 <div class="hd">${t('tab.friends')}</div>
 <form class="pad" id="fradd"><input type="text" id="frname" aria-label="${t('friends.username')}" placeholder="${t('friends.username')}" autocomplete="off"><button class="btn btn-primary btn-block">${t('friends.send_request')}</button></form>
 <div id="frsent" class="note"></div>
 <div id="frlist"></div>
 <div id="frstash"></div>
 <div id="frsuggest"></div>
 <div class="note">${t('friends.your_username', {name: esc(user)})}</div>`
 : `<div class="note">${t('friends.need_account')}</div>
 <div class="pad"><button class="btn btn-primary btn-block" id="frjoin">${t('friends.sign_in')}</button></div>`) + `</div>`);
// Who you are and what others see, under the sign-in and sync controls every copy of Stitcharr has.
if (user) el('p-settings').insertAdjacentHTML('beforebegin', `
 <div id="seterr" class="err" role="alert" hidden></div>
 <div class="hd">${t('account.profile')}</div>
 <div class="row">${face(user)}<div class="t"><b>${t('account.picture')}</b><small>${t('account.picture_help')}</small></div><button class="mini" id="frpic">${t('account.choose')}</button><button class="mini" id="frnopic">${t('common.remove')}</button></div>
 <form class="pad" id="setname"><label for="setuser">${t('account.username')}</label><input type="text" id="setuser" value="${esc(user)}" maxlength="20" autocomplete="off" autocapitalize="none"><button class="btn btn-primary btn-block">${t('account.save_username')}</button></form>
 <div class="hd">${t('account.privacy')}</div>
 <div class="src"><label class="set-check"><input type="checkbox" id="setsuggest" disabled> ${t('account.suggest_me')}</label>
  <label class="set-check"><input type="checkbox" id="setshare" disabled> ${t('account.share_stash')}</label>
  <small>${t('account.privacy_note')}</small></div>`);

function friends() {
  const named = k => { const [b, c] = k.split('|'); const t = find(b, c); return {t, label: bn(b) + ' ' + (t ? t.c : c)}; };
  const row = (k, small, buttons) => { const {t, label} = named(k);
    return `<div class="row"><span class="sw" style="background:${t ? bg(t) : '#888'}"></span><div class="t"><b>${esc(label)}</b><small>${small}</small></div>${buttons}</div>`; };
  const button = (act, text, data = {}) => `<button class="mini" data-act="${act}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' ')}>${esc(text)}</button>`;
  const oops = e => { const b = el('frerr'); b.textContent = e ? e.message : ''; b.hidden = !e; if (e) b.scrollIntoView({block: 'nearest'}); };

  const person = (name, buttons) => `<div class="row">${face(name)}<div class="t"><b>${esc(name)}</b></div>${buttons}</div>`;
  const friend = (name, buttons) => `<div class="row"><button class="fr-who" data-act="stash" data-user="${esc(name)}" aria-label="${t('friends.show_stash', {name: esc(name)})}">${face(name)}<b>${esc(name)}</b></button>${buttons}</div>`;
  // A friend's stash as colours, grouped by family and shaded light to dark. Tapping a shade asks for it.
  function stashView(name, theirs) {
    const all = Object.entries(theirs).map(([k, qty]) => ({k, qty, ...named(k)}));
    const unknown = t('friends.not_in_data');
    const groups = new Map([...FAM, unknown].map(f => [f, []]));
    all.forEach(x => groups.get(!x.t ? unknown : family(x.t.h)).push(x));
    const skeins = all.reduce((n, x) => n + x.qty, 0);
    const shade = x => `<button class="fr-shade" data-act="ask" data-to="${esc(name)}" data-thread="${esc(x.k)}" title="${esc(x.label + (x.t ? ' · ' + x.t.n : ''))}" aria-label="${t('friends.ask_for_label', {thread: esc(x.label), skeins: t('count.skeins', {n: x.qty})})}"><span style="background:${x.t ? bg(x.t) : '#888'}"></span><small>${esc(x.label)}${x.qty > 1 ? ' ×' + x.qty : ''}</small></button>`;
    return `<div class="hd">${t('friends.stash_heading', {name: esc(name), threads: t('count.threads', {n: all.length}), skeins: t('count.skeins', {n: skeins})})}</div>` +
      `<div class="note">${all.length ? t('friends.tap_shade') : t('friends.empty_stash')}</div>` +
      [...groups].filter(([, list]) => list.length).map(([family_, list]) => {
        list.sort((a, z) => (a.t && z.t ? hsl(z.t.h).l - hsl(a.t.h).l : 0));
        return `<div class="fr-fam">${esc(family_)}</div><div class="fr-shades">${list.map(shade).join('')}</div>`;
      }).join('');
  }
  const setPicture = async url => {
    try { await api('PUT', '/api/me/picture', await shrink(url), true); pictureVersion = Date.now(); redraw(); }
    catch (e) { setErr(e); }
  };
  function redraw() {
    const mine = el('frpic').closest('.row').querySelector('.face');
    mine.outerHTML = face(user);
    refresh().catch(oops);
  }
  el('frpic').onclick = () => env.pickPicture(setPicture);
  el('frnopic').onclick = async () => { await api('DELETE', '/api/me/picture').catch(oops); pictureVersion = Date.now(); redraw(); };
  const setErr = e => { el('seterr').textContent = e ? e.message : ''; el('seterr').hidden = !e; };
  el('setname').onsubmit = async e => {
    e.preventDefault(); setErr();
    const name = el('setuser').value.trim().toLowerCase();
    if (!name || name === user) return;
    try {
      const answer = await api('POST', '/api/me/name', {username: name});
      env.renamed(answer.username);
    } catch (x) { setErr(x); }
  };
  el('cexport').insertAdjacentHTML('afterend', `<button class="mini" id="cask">${t('friends.ask_friend')}</button>`);
  document.body.insertAdjacentHTML('beforeend', `<dialog id="pick" aria-labelledby="picktitle"><h2 id="picktitle">${t('friends.pick_title')}</h2>
   <form id="pickform"><label class="set-check"><input type="radio" name="what" value="missing" checked> <span id="pickmissing"></span></label>
   <label class="set-check"><input type="radio" name="what" value="all"> <span id="pickall"></span></label>
   <label for="pickto">${t('friends.friend')}</label><select id="pickto"></select><p id="pickhas" class="note" role="status"></p>
   <label for="picknote">${t('friends.message')}</label><input type="text" id="picknote" maxlength="150" autocomplete="off">
   <button class="btn btn-primary btn-block" id="picksend">${t('common.send')}</button><button type="button" class="btn btn-outlined btn-block" id="pickclose">${t('common.close')}</button></form></dialog>`);
  let pattern = null, holders = {};
  const wanted = () => pattern.rows.map(r => r.k).filter(k => document.querySelector('[name=what]:checked').value === 'all' || !have(k));
  const howMany = () => {
    const list = [...new Set(wanted())], name = el('pickto').value;
    const has = list.filter(k => (holders[k] || []).some(f => f.username === name)).length;
    el('pickhas').textContent = !name ? t('friends.add_first') : !list.length ? t('friends.have_all') : t('friends.has_of', {name, count: has, total: list.length});
    el('picksend').disabled = !name || !list.length;
  };
  el('cask').onclick = async () => {
    try {
      pattern = window.__patternThreads();
      const keys = [...new Set(pattern.rows.map(r => r.k))];
      const [f, found] = await Promise.all([api('GET', '/api/friends'), api('GET', '/api/lookup?threads=' + encodeURIComponent(keys.join(',')))]);
      holders = found;
      el('pickto').innerHTML = f.friends.map(n => `<option>${esc(n)}</option>`).join('');
      el('pickmissing').textContent = t('friends.pick_missing', {count: keys.filter(k => !have(k)).length});
      el('pickall').textContent = t('friends.pick_all', {count: keys.length});
      howMany(); el('pick').showModal();
    } catch (e) { banner(e.message); }
  };
  el('pickform').onchange = howMany;
  el('pickclose').onclick = () => el('pick').close();
  el('pickform').onsubmit = async e => {
    e.preventDefault();
    try {
      await api('POST', '/api/requests/pick', {to: el('pickto').value, threads: [...new Set(wanted())],
        note: (t('friends.note_for', {name: pattern.name}) + (el('picknote').value ? ': ' + el('picknote').value : '')).slice(0, 200)});
      el('pick').close(); el('picknote').value = ''; window.__pdfDone(t('friends.asked_many')); await refresh();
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
    try { await navigator.clipboard.writeText(el('frlink').value); el('frcopy').textContent = t('friends.copied'); }
    catch { el('frcopy').textContent = t('friends.press_copy'); }
  };

  const status = s => ({open: t('friends.status_waiting'), accepted: t('friends.status_accepted'), declined: t('friends.status_declined'), cancelled: t('friends.status_cancelled')}[s] || s);
  async function refresh() {
    const [f, r, others] = await Promise.all([api('GET', '/api/friends'), api('GET', '/api/requests'), api('GET', '/api/suggested')]);
    el('frsuggest').innerHTML = others.length ? `<div class="hd">${t('friends.suggested')}</div>` + others.map(u => person(u, button('suggest', t('friends.add'), {user: u}))).join('') : '';
    const waiting = r.incoming.filter(x => x.status === 'open');
    const count = waiting.length + f.incoming.length;
    el('frbadge').textContent = count; el('frbadge').hidden = !count;
    el('frreq').innerHTML =
      (f.incoming.length ? `<div class="hd">${t('friends.requests')}</div>` + f.incoming.map(u => person(u, button('befriend', t('friends.accept'), {user: u}) + button('unfriend', t('friends.ignore'), {user: u}))).join('') : '') +
      (waiting.length ? `<div class="hd">${t('friends.asking_you')}</div>` + waiting.map(x => row(x.thread, `${t('friends.asks_for', {name: esc(x.username), count: x.qty})}${x.note ? ': ' + esc(x.note) : ''}<br>${!have(x.thread) ? t('friends.not_in_stash') : st.loc[x.thread] ? t('friends.yours_at', {place: esc(locCode(x.thread))}) : t('friends.in_stash')}`, button('accept', t('common.yes'), {id: x.id}) + button('decline', t('common.no'), {id: x.id}))).join('') : '') +
      (r.outgoing.length ? `<div class="hd">${t('friends.you_asked')}</div>` + r.outgoing.slice(0, 20).map(x => row(x.thread, `${t('friends.from', {count: x.qty, name: esc(x.username)})}: ${status(x.status)}`, x.status === 'open' ? button('cancel', t('common.cancel'), {id: x.id}) : '')).join('') : '');
    el('frsent').textContent = f.sent.length ? t('friends.waiting_for', {names: f.sent.join(', ')}) : '';
    el('frlist').innerHTML = f.friends.length ? f.friends.map(u => friend(u, button('unfriend', t('common.remove'), {user: u}))).join('') : `<div class="note">${t('friends.none')}</div>`;
  }

  async function who(keys, into) {
    const found = await api('GET', '/api/lookup?threads=' + encodeURIComponent(keys.join(',')));
    el(into).innerHTML = keys.map(k => { const have = found[k] || [];
      if (!have.length) return row(k, t('friends.nobody'), '');
      const asks = have.map(h => button('ask', t('friends.ask_name', {name: h.username}), {to: h.username, thread: k})).join('') +
        (have.length > 1 ? button('ask', t('friends.ask_all', {count: have.length}), {to: have.map(h => h.username).join(','), thread: k}) : '');
      return row(k, have.map(h => t('friends.has', {name: esc(h.username), count: h.qty})).join(', '), asks); }).join('');
  }

  el('frfind').onsubmit = async e => {
    e.preventDefault(); oops();
    const m = el('frq').value.trim().toLowerCase().match(/^(dmc|anchor|cosmo|madeira)?\s*(.+)$/);
    const all = !m ? [] : m[1] ? [find(m[1], m[2])].filter(Boolean) : findAll(m[2]);
    if (!all.length) return oops(new Error(t('friends.no_thread')));
    await who(all.map(key), 'frfound').catch(oops);
  };
  el('frmissing').onclick = async () => {
    oops();
    const missing = new Set();
    st.patterns.forEach(p => parsePattern(p.text, p.brand || 'dmc').found.forEach(t => { if (!have(key(t))) missing.add(key(t)); }));
    if (!missing.size) el('frmiss').innerHTML = `<div class="note">${t('friends.palettes_complete')}</div>`;
    else await who([...missing], 'frmiss').catch(oops);
  };
  el('fradd').onsubmit = async e => {
    e.preventDefault(); oops();
    const username = el('frname').value.trim();
    if (!username) return;
    try { await api('POST', '/api/friends', {username}); el('frname').value = ''; await refresh();
      if (!el('frsent').textContent) el('frsent').textContent = t('friends.sent'); } catch (x) { oops(x); }
  };
  el('p-friends').addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const {act, user: who_, id, to, thread} = b.dataset;
    oops();
    try {
      if (act === 'suggest') await api('POST', '/api/friends', {username: who_});
      else if (act === 'befriend') await api('POST', `/api/friends/${encodeURIComponent(who_)}/accept`);
      else if (act === 'unfriend') { if (await ask(t('friends.remove_question', {name: who_})) === null) return; await api('DELETE', `/api/friends/${encodeURIComponent(who_)}`); el('frstash').innerHTML = ''; }
      else if (act === 'stash') {
        const theirs = await api('GET', `/api/friends/${encodeURIComponent(who_)}/stash`);
        el('frstash').innerHTML = stashView(who_, theirs);
        el('frstash').scrollIntoView({block: 'start'});
        return;
      } else if (act === 'ask') {
        const message = await ask(t('friends.ask_message', {thread: named(thread).label}), true);
        if (message === null) return;
        await api('POST', '/api/requests', {to: to.split(','), thread, qty: 1, note: message.slice(0, 200)});
        (b.querySelector('small') || b).textContent = t('friends.asked'); b.disabled = true;
      } else await api('POST', `/api/requests/${id}/${act}`);
      await refresh();
    } catch (x) { oops(x); }
  });
  document.querySelector('[data-tab=friends]').addEventListener('click', () => env.sync().then(refresh).catch(oops));
  refresh().catch(oops);
  setInterval(() => { if (document.visibilityState === 'visible') refresh().catch(() => {}); }, 60000);
}

// ---------- anonymous telemetry ----------
// Which screens get used, and the colours people give threads. No account or identifier goes with it.
const TELE = 'stitcharr.telemetry';
const declined = () => (kept.get(TELE) || (env.web ? 'on' : 'off')) === 'off' || navigator.doNotTrack === '1' || navigator.globalPrivacyControl === true;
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
  kept.set(TELE + '.sent', JSON.stringify([...told].slice(-500)));
  report([], fresh);
}
setInterval(reportShades, 5000);
document.querySelector('.bar-tab').addEventListener('click', e => {
  const tab = e.target.closest('.tab-item');
  if (tab) report(['tab:' + tab.dataset.tab], []);
});
el('ppdf').addEventListener('click', () => report(['pdf'], []));
el('p-settings').insertAdjacentHTML('beforeend', `<div class="hd">${t('account.telemetry')}</div>
 <div class="src"><label class="set-check"><input type="checkbox" id="settele"> ${t('account.share_usage')}</label>
  <small>${t('account.telemetry_note')}</small></div>`);
el('settele').checked = !declined();
el('settele').onchange = e => { kept.set(TELE, e.target.checked ? 'on' : 'off'); };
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
document.body.insertAdjacentHTML('beforeend', `<button type="button" id="fbopen">${t('feedback.button')}</button>
 <dialog id="fb" aria-labelledby="fbtitle"><form id="fbform">
  <h2 id="fbtitle">${t('feedback.title')}</h2>
  <label for="fbtext">${t('feedback.what')}</label><textarea id="fbtext" rows="5" maxlength="2000" required></textarea>
  <label for="fbcontact">${t('feedback.contact')}</label><input type="text" id="fbcontact" maxlength="100" autocomplete="off">
  <label class="set-check"><input type="checkbox" id="fbattach" checked> ${t('feedback.attach')}</label>
  <details><summary>${t('feedback.attached')}</summary><pre id="fbdetails"></pre></details>
  <p><small>${t('feedback.note')}</small></p>
  <p id="fbmsg" role="status"></p>
  <button class="btn btn-primary btn-block" id="fbsend">${t('common.send')}</button>
  <button type="button" class="btn btn-outlined btn-block" id="fbclose">${t('common.close')}</button>
 </form></dialog>`);
let attached = {};
el('fbopen').onclick = () => {
  const labels = {screen: t('feedback.detail_screen'), window: t('feedback.detail_window'), browser: t('feedback.detail_browser'), theme: t('feedback.detail_theme'), signed_in: t('feedback.detail_signed_in'), threads: t('feedback.detail_threads'), palettes: t('feedback.detail_palettes'), errors: t('feedback.detail_errors')};
  attached = details();
  el('fbdetails').textContent = Object.entries(attached).map(([k, v]) => labels[k] + ': ' + v).join('\n');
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
    el('fbtext').value = ''; el('fbmsg').textContent = t('feedback.thanks');
  } catch (x) { el('fbmsg').textContent = x.message; el('fbsend').disabled = false; }  // what was typed stays
};

if (user) friends();
else el('frjoin').onclick = () => { document.querySelector('[data-tab=account]').click(); };
return {ask};
};

// In the apps, the page can't reach the server itself: it queues requests, the app sends them
// with its sign-in and hands each answer back.
window.__appSocial = user => {
  if (window.__apiTake) return;
  const waiting = new Map(), queue = [], faces = new Map();
  let count = 0;
  const api = async (method, url, body, raw) => {
    if (raw) body = await new Promise(done => { const r = new FileReader(); r.onload = () => done(r.result.split(',')[1]); r.readAsDataURL(body); });
    const id = ++count;
    queue.push({id, method, url, body: body === undefined ? null : body, raw: !!raw});
    return new Promise((ok, no) => waiting.set(id, {ok, no}));
  };
  window.__apiTake = () => queue.length ? JSON.stringify(queue.splice(0)) : '';
  window.__apiDone = (id, status, data) => {
    const w = waiting.get(id); if (!w) return;
    waiting.delete(id);
    if (status >= 200 && status < 300) w.ok(data);
    else w.no(Object.assign(new Error((data && typeof data.detail === 'string' && data.detail) || t('error.no_connection')), {status}));
  };
  const banner = text => { const b = document.getElementById('ppdfmsg'); if (b) { b.textContent = text; b.style.display = text ? 'block' : 'none'; } };
  let picked = null;
  window.__picturePicked = url => { if (picked) picked(url); };
  window.__social({
    web: false, user, api, banner,
    sync: async () => { window.__accountCmd = JSON.stringify({op: 'sync', at: Date.now()}); },
    loadFace: async (img, name, version) => {
      const key = name + '?' + version;
      if (!faces.has(key)) faces.set(key, api('GET', `/api/users/${encodeURIComponent(name)}/picture`).then(d => d.uri, () => null));
      const uri = await faces.get(key);
      if (uri) img.src = uri; else img.remove();
    },
    pickPicture: done => {
      if (!/iP(hone|ad|od)/.test(navigator.userAgent)) { picked = done; window.__pictureReq = Date.now(); return; }
      const input = Object.assign(document.createElement('input'), {type: 'file', accept: 'image/*', hidden: true});
      input.onchange = () => {
        const reader = new FileReader();
        reader.onload = () => done(reader.result);
        if (input.files[0]) reader.readAsDataURL(input.files[0]);
        input.remove();
      };
      document.body.appendChild(input).click();
    },
    renamed: name => { window.__renamed = name; },
  });
};
