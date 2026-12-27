const $ = id => document.getElementById(id);
let creating = false;
$('swap').onclick = () => {
  creating = !creating;
  $('inv').hidden = !creating;
  $('go').textContent = creating ? 'Create account' : 'Sign in';
  $('swap').textContent = creating ? 'I already have an account' : 'I have an invite code';
  $('f').password.autocomplete = creating ? 'new-password' : 'current-password';
  $('err').textContent = '';
};
$('f').onsubmit = async e => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData($('f')));
  if (!creating) delete body.invite;
  const r = await fetch(creating ? '/api/register' : '/api/login', {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-Stitcharr': '1'}, body: JSON.stringify(body)});
  if (r.ok) return location.reload();
  const detail = (await r.json().catch(() => ({}))).detail;
  $('err').textContent = typeof detail === 'string' ? detail : 'That didn’t work. Check what you typed.';
};
