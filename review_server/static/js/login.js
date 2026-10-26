/* Login page. The password is read from the field, sent once in the POST body and the field is cleared;
 * it is never stored (no localStorage, no URL, no cookie from here). */
(function () {
  'use strict';
  var C = window.Common, api = window.WebApi.createApi();
  var form = C.$('#login-form'), err = C.$('#login-error'), btn = C.$('#login-submit');
  C.watchOnline();
  function fail(msg) { err.textContent = msg; }
  function after(j) {
    var next = C.nextParam();
    if (j && j.must_change) C.go('password.html?next=' + encodeURIComponent(next));
    else C.go(next);
  }
  // already signed in? skip the form
  api.meQuiet().then(function (j) { if (j && j.user) after(j); }, function () {});
  var busy = false;
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (busy) return;
    var u = C.$('#username').value.trim(), pw = C.$('#password').value;
    fail('');
    if (!u || !pw) { fail('Please enter your username and password.'); (u ? C.$('#password') : C.$('#username')).focus(); return; }
    busy = true; btn.disabled = true;
    api.login(u, pw).then(function (j) {
      C.$('#password').value = '';
      after(j);
    }, function (e) {
      busy = false; btn.disabled = false;
      C.$('#password').value = '';
      if (e.status === 401) fail('Username or password is not correct.');
      else if (e.status === 429) fail(e.message);
      else if (e.status === 0) fail('Cannot reach the server. Check your connection and try again.');
      else fail(e.message || 'Sign-in failed.');
      C.$('#password').focus();
    });
  });
})();
