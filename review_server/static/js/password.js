/* Change-password page (also the forced first-login step). */
(function () {
  'use strict';
  var C = window.Common, api = window.WebApi.createApi();
  var form = C.$('#pw-form'), err = C.$('#pw-error'), btn = C.$('#pw-submit');
  C.watchOnline();
  var next = C.nextParam();
  api.me().then(function (j) {
    if (j && j.must_change) C.$('#forced').classList.remove('hidden');
    else C.$('#pw-cancel').classList.remove('hidden');
  }, function () {});
  var busy = false;
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (busy) return;
    var o = C.$('#old').value, n1 = C.$('#new1').value, n2 = C.$('#new2').value;
    err.textContent = '';
    if (!o) { err.textContent = 'Enter your current password.'; C.$('#old').focus(); return; }
    if (n1.length < 12) { err.textContent = 'The new password must have at least 12 characters.'; C.$('#new1').focus(); return; }
    if (n1 !== n2) { err.textContent = 'The two new passwords are not the same.'; C.$('#new2').focus(); return; }
    if (n1 === o) { err.textContent = 'The new password must be different from the current one.'; C.$('#new1').focus(); return; }
    busy = true; btn.disabled = true;
    api.changePassword(o, n1).then(function () {
      ['#old', '#new1', '#new2'].forEach(function (s) { C.$(s).value = ''; });
      err.textContent = '';
      C.go(next);
    }, function (e) {
      busy = false; btn.disabled = false;
      ['#old', '#new1', '#new2'].forEach(function (s) { C.$(s).value = ''; });
      err.textContent = e.status === 0 ? 'Cannot reach the server. Try again.' : (e.message || 'Password not changed.');
      C.$('#old').focus();
    });
  });
})();
