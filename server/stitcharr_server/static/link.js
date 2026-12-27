const ok = document.getElementById('ok');
if (ok) ok.onclick = async () => {
  ok.disabled = true;
  const url = ok.dataset.url || `/api/device/${ok.dataset.code}/approve`;
  const r = await fetch(url, {method: 'POST', headers: {'X-Stitcharr': '1'}});
  document.getElementById('out').textContent = r.ok ? ok.dataset.done || 'Connected. You can close this page and go back to the app.'
    : ((await r.json().catch(() => ({}))).detail || 'That didn’t work.');
};
