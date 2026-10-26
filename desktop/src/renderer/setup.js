'use strict';
const input = document.getElementById('url');
const err = document.getElementById('err');
const cancel = document.getElementById('cancel');
window.museumShell.getServerUrl().then((u) => {
  if (u) { input.value = u; cancel.hidden = false; }
});
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  err.textContent = '';
  const r = await window.museumShell.setServerUrl(input.value);
  if (!r || !r.ok) err.textContent = (r && r.error) || 'Could not save the address.';
});
cancel.addEventListener('click', () => window.museumShell.retry());
document.documentElement.dataset.ready = '1';
