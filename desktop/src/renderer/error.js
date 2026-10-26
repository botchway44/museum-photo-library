'use strict';
const p = new URLSearchParams(location.search);
const code = (p.get('code') || '').replace(/[^A-Z0-9_ -]/gi, '').slice(0, 60);
document.getElementById('detail').textContent = code ? `Error: ${code}` : '';
document.getElementById('retry').addEventListener('click', () => window.museumShell.retry());
document.getElementById('change').addEventListener('click', () => window.museumShell.changeServer());
document.documentElement.dataset.ready = '1';
