/* Help page: the text is plain HTML. This only wires the two buttons and fills in the contact line the project lead may have set. */
(function () {
  'use strict';
  var C = window.Common, $ = C.$, api = window.WebApi.createApi();
  C.watchOnline();
  $('#help-tour').addEventListener('click', function () { if (window.AppNav) window.AppNav.openTour(); });
  $('#help-keys').addEventListener('click', function () { if (window.AppNav) window.AppNav.openShortcuts(); });
  api.overview().then(function (o) {
    if (o && typeof o.contact === 'string' && o.contact) $('#contact-line').textContent = 'Contact: ' + o.contact + ' (the person who gave you your login can also help).';
  }, function () {});
})();
