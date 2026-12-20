/* DOM glue for the invoice checklist. Writes text via textContent only. Local storage only. */
(function () {
  'use strict';
  var C = window.InvoiceCore;
  var KEY = 'invoice_checklist_v1';
  var state = { template: [], runs: [] };
  var current = null;
  var $ = function (id) { return document.getElementById(id); };
  function status(m) { $('status').textContent = m; }
  function uid() { return 'r' + Date.now().toString(36) + Math.floor(Math.random() * 1e6).toString(36); }

  function load() {
    var text = null;
    try { text = window.localStorage.getItem(KEY); } catch (e) { /* in-memory */ }
    var r = C.deserialize(text);
    state = r.state;
    if (!r.ok) status('Saved data was unreadable and was ignored.');
  }
  function save() {
    try { window.localStorage.setItem(KEY, C.serialize(state)); }
    catch (e) { status('Could not save: storage is unavailable.'); }
  }
  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function pickRun() { return state.runs.filter(function (r) { return r.id === current; })[0] || null; }

  function render() {
    $('template').value = state.template.join('\n');
    var pick = $('run-pick'); pick.textContent = '';
    state.runs.slice().sort(function (a, b) { return a.date < b.date ? 1 : -1; }).forEach(function (r) {
      var o = document.createElement('option'); o.value = r.id; o.textContent = r.date; pick.appendChild(o);
    });
    if (!pickRun() && state.runs.length) current = pick.options[0].value;
    if (current) pick.value = current;
    var run = pickRun();
    var ul = $('items'); ul.textContent = '';
    var c = C.completion(run);
    $('pct').textContent = c.percent === null ? 'unknown (no run selected)' : c.percent + '% (' + c.done + ' of ' + c.total + ')';
    if (!run) return;
    run.items.forEach(function (it, i) {
      var li = document.createElement('li');
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.id = 'it' + i; cb.checked = it.done;
      var lb = document.createElement('label'); lb.setAttribute('for', cb.id); lb.textContent = it.text; lb.style.display = 'inline';
      cb.addEventListener('change', function () { state.runs = C.toggle(state.runs, run.id, i); save(); render(); });
      li.appendChild(cb); li.appendChild(document.createTextNode(' ')); li.appendChild(lb); ul.appendChild(li);
    });
  }

  function init() {
    load(); $('run-date').value = today();
    $('save-template').addEventListener('click', function () {
      var v = C.validateTemplate($('template').value.split('\n').filter(function (l, i, a) { return l.trim() || i < a.length - 1; }));
      $('err-template').textContent = v.errors.join(' ');
      $('template').setAttribute('aria-invalid', v.ok ? 'false' : 'true');
      if (!v.ok) { status('Please fix the template.'); return; }
      state.template = v.items; save(); render(); status('Template saved.');
    });
    $('start-run').addEventListener('click', function () {
      var id = uid(); var r = C.startRun(state.runs, state.template, id, $('run-date').value);
      $('err-run').textContent = r.errors.join(' ');
      if (!r.ok) { status('Could not start the run.'); return; }
      state.runs = r.runs; current = id; save(); render(); status('Run started.');
    });
    $('run-pick').addEventListener('change', function () { current = $('run-pick').value; render(); });
    $('export').addEventListener('click', function () {
      var run = pickRun(); if (!run) { status('Select a run first.'); return; }
      $('export-out').value = C.toCSV(run); $('export-out').hidden = false; status('CSV ready below.');
    });
    $('delete-run').addEventListener('click', function () {
      var run = pickRun(); if (!run) return;
      state.runs = C.removeRun(state.runs, run.id); current = null; save(); render(); status('Run deleted.');
    });
    render();
  }
  document.addEventListener('DOMContentLoaded', init);
})();
