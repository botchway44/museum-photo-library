/* Zoom and pan for photographs and face crops on the review page. The geometry is in applogic.js (unit-tested).
 * Zoom: the + / - / Fit buttons, Ctrl or Cmd + mouse wheel (also a trackpad pinch), double-click, two-finger pinch on a touch screen.
 * Pan: drag the picture while it is zoomed. Keys + - 0 act on the picture you last pointed at. Plain scrolling is left alone.
 * The picture is moved with a CSS transform set from script (allowed by the strict style policy: no style attributes in the HTML). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, L = window.AppLogic;
  var registry = [], active = null;

  function attach(container, inner, opts) {
    opts = opts || {};
    var view = L.fitView(), pointers = {}, pinch0 = 0, moved = 0, dragFrom = null;
    var label = opts.label || 'photograph';

    function size() { return { w: container.clientWidth || 1, h: container.clientHeight || 1 }; }
    function apply(v) {
      view = v;
      inner.style.transform = v.s === 1 ? '' : 'translate(' + v.x.toFixed(2) + 'px,' + v.y.toFixed(2) + 'px) scale(' + v.s.toFixed(4) + ')';
      container.classList.toggle('zoomed', v.s > 1);
      container.setAttribute('data-zoom', v.s.toFixed(2));
    }
    function zoomTo(s2, px, py) { var z = size(); if (px === undefined) { px = z.w / 2; py = z.h / 2; } apply(L.zoomAt(view, s2, px, py, z.w, z.h)); }
    function local(ev) { var r = container.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }

    var ctl = el('div', { class: 'zctl', role: 'group', 'aria-label': 'Zoom the ' + label });
    function zb(text, title, fn, id) {
      var b = el('button', { type: 'button', class: 'zbtn', title: title, 'aria-label': title });
      b.textContent = text;
      b.addEventListener('click', function (ev) { ev.stopPropagation(); fn(); });
      b.addEventListener('dblclick', function (ev) { ev.stopPropagation(); });
      b.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
      ctl.append(b);
    }
    zb('+', 'Zoom in (+)', function () { zoomTo(view.s * 1.5); });
    zb('−', 'Zoom out (-)', function () { zoomTo(view.s / 1.5); });
    zb('Fit', 'Show the whole picture (0)', function () { apply(L.fitView()); });
    container.append(ctl);

    container.addEventListener('wheel', function (ev) {
      if (!(ev.ctrlKey || ev.metaKey)) return;     // ordinary scrolling keeps scrolling the page
      ev.preventDefault();
      var p = local(ev), z = size();
      apply(L.zoomAt(view, view.s * L.wheelFactor(ev.deltaY), p.x, p.y, z.w, z.h));
    }, { passive: false });
    container.addEventListener('dblclick', function (ev) {
      if (ev.target.closest && ev.target.closest('.zctl')) return;
      var p = local(ev);
      if (view.s > 1) apply(L.fitView()); else zoomTo(2.5, p.x, p.y);
    });
    container.addEventListener('pointerenter', function () { active = api; });
    container.addEventListener('focusin', function () { active = api; });
    container.addEventListener('pointerdown', function (ev) {
      if (ev.target.closest && ev.target.closest('.zctl')) return;
      pointers[ev.pointerId] = local(ev);
      moved = 0;
      var ids = Object.keys(pointers);
      if (ids.length === 2) { pinch0 = dist(); dragFrom = null; }
      else if (view.s > 1) { dragFrom = local(ev); container.classList.add('dragging'); try { container.setPointerCapture(ev.pointerId); } catch (e) { /* not capturable */ } }
    });
    container.addEventListener('pointermove', function (ev) {
      if (!pointers[ev.pointerId]) return;
      var p = local(ev), z = size(), ids = Object.keys(pointers);
      pointers[ev.pointerId] = p;
      if (ids.length >= 2 && pinch0 > 0) {
        var d = dist(), m = mid();
        apply(L.pinch(view, pinch0, d, m.x, m.y, z.w, z.h));
        pinch0 = d; moved = 99;
      } else if (dragFrom && view.s > 1) {
        var dx = p.x - dragFrom.x, dy = p.y - dragFrom.y;
        moved += Math.abs(dx) + Math.abs(dy);
        dragFrom = p;
        apply(L.panBy(view, dx, dy, z.w, z.h));
      }
    });
    function end(ev) {
      delete pointers[ev.pointerId];
      if (Object.keys(pointers).length < 2) pinch0 = 0;
      if (!Object.keys(pointers).length) { dragFrom = null; container.classList.remove('dragging'); }
    }
    container.addEventListener('pointerup', end);
    container.addEventListener('pointercancel', end);
    // a drag that moved the picture must not also "click" a face box under the pointer
    container.addEventListener('click', function (ev) { if (moved > 6) { ev.stopPropagation(); ev.preventDefault(); moved = 0; } }, true);
    function dist() { var k = Object.keys(pointers), a = pointers[k[0]], b = pointers[k[1]]; return Math.hypot(a.x - b.x, a.y - b.y); }
    function mid() { var k = Object.keys(pointers), a = pointers[k[0]], b = pointers[k[1]]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; }

    var api = { container: container, zoomIn: function () { zoomTo(view.s * 1.5); }, zoomOut: function () { zoomTo(view.s / 1.5); }, reset: function () { apply(L.fitView()); },
                zoom: function (s, x, y) { zoomTo(s, x, y); }, view: function () { return view; } };
    registry.push(api);
    return api;
  }

  function live() { registry = registry.filter(function (v) { return document.contains(v.container); }); return registry; }
  function current() { var l = live(); return active && l.indexOf(active) >= 0 ? active : l[0]; }
  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (document.querySelector('.overlay')) return;
    var v = current();
    if (!v) return;
    if (ev.key === '+' || ev.key === '=') { v.zoomIn(); ev.preventDefault(); }
    else if (ev.key === '-' || ev.key === '_') { v.zoomOut(); ev.preventDefault(); }
    else if (ev.key === '0') { live().forEach(function (x) { x.reset(); }); ev.preventDefault(); }
  });

  window.Viewer = { attach: attach, all: live };
})();
