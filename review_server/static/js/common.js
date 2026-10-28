/* DOM helpers shared by all pages. Text is ONLY ever put into the page with textContent / createTextNode:
 * names, notes and usernames are data, never HTML. (No innerHTML, no inline handlers, no inline scripts: strict CSP.)
 */
(function () {
  'use strict';
  var SAFE_ATTR = /^(id|class|type|href|src|alt|title|name|value|placeholder|rows|for|role|tabindex|download|loading|colspan|scope|accept|autocomplete|disabled|checked|maxlength|min|max|step|open|aria-[a-z]+|data-[a-z-]+)$/;
  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === false || v === null || v === undefined) return;
      if (!SAFE_ATTR.test(k)) throw new Error('attribute not allowed: ' + k);
      if (k === 'href' || k === 'src') {
        var s = String(v);
        if (!/^(\/(?!\/)|[a-z0-9_.-]+\.html|#|\?)/i.test(s) || /^\s*(javascript|data|vbscript):/i.test(s)) throw new Error('unsafe url');
      }
      if (k === 'class') e.className = v;
      else if (k === 'value') e.value = v;
      else if (k === 'disabled' || k === 'checked') e[k] = true;
      else e.setAttribute(k, v === true ? '' : String(v));
    });
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function setMsg(text, bad) { var m = $('#msg'); if (!m) return; m.textContent = text || ''; m.className = bad ? 'msg bad' : 'msg'; }

  // offline banner: shown whenever the browser reports no connection
  function watchOnline(cb) {
    var box = $('#offline');
    function upd() {
      var on = navigator.onLine !== false;
      if (box) box.classList.toggle('hidden', on);
      if (cb) cb(on);
    }
    window.addEventListener('online', upd);
    window.addEventListener('offline', upd);
    upd();
  }
  function nextParam() {
    var v = null;
    try { v = new URLSearchParams(location.search).get('next'); } catch (e) { v = null; }
    return window.WebApi.safeNext(v, 'home.html');
  }
  function go(url) { location.assign(url); }

  // csp violations: remembered for tests, otherwise silent
  window.__csp = [];
  document.addEventListener('securitypolicyviolation', function (e) { window.__csp.push(e.violatedDirective + ' ' + e.blockedURI); });

  window.Common = { el: el, $: $, clear: clear, setMsg: setMsg, watchOnline: watchOnline, nextParam: nextParam, go: go };
})();
