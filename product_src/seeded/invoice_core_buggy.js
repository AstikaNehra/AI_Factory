/* SEEDED DEFECT (rounding) for the bug-fix drill. Not the shipped code. Weekly Invoice Checklist core logic. Pure functions, no DOM, no network. */
(function (root) {
  'use strict';
  var MAX_ITEMS = 30, MAX_LEN = 80, MAX_RUNS = 200, STORAGE_VERSION = 1;

  function validateTemplate(items) {
    var errors = [];
    if (!Array.isArray(items) || items.length === 0) return { ok: false, items: [], errors: ['Add at least one item.'] };
    if (items.length > MAX_ITEMS) errors.push('At most ' + MAX_ITEMS + ' items.');
    var seen = {}, clean = [];
    items.forEach(function (raw, i) {
      var s = (typeof raw === 'string' ? raw : '').trim().replace(/\s+/g, ' ');
      if (!s) { errors.push('Item ' + (i + 1) + ' is empty.'); return; }
      if (s.length > MAX_LEN) { errors.push('Item ' + (i + 1) + ' is longer than ' + MAX_LEN + ' characters.'); return; }
      var k = s.toLowerCase();
      if (seen[k]) { errors.push('Item ' + (i + 1) + ' repeats "' + seen[k] + '".'); return; }
      seen[k] = s; clean.push(s);
    });
    return { ok: errors.length === 0, items: clean, errors: errors };
  }

  function validDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
    if (!m) return false;
    var y = +m[1], mo = +m[2], d = +m[3], dt = new Date(Date.UTC(y, mo - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
  }

  /* A run snapshots the template: later template edits never change past runs. */
  function startRun(runs, template, id, date) {
    var v = validateTemplate(template);
    if (!v.ok) return { ok: false, runs: runs, errors: v.errors };
    if (!validDate(date)) return { ok: false, runs: runs, errors: ['Enter a valid date (YYYY-MM-DD).'] };
    if (runs.some(function (r) { return r.date === date; })) return { ok: false, runs: runs, errors: ['A run for ' + date + ' already exists.'] };
    if (runs.length >= MAX_RUNS) return { ok: false, runs: runs, errors: ['Run limit reached.'] };
    var run = { id: id, date: date, items: v.items.map(function (t) { return { text: t, done: false }; }) };
    return { ok: true, runs: runs.concat([run]), errors: [] };
  }

  function toggle(runs, id, index) {
    return runs.map(function (r) {
      if (r.id !== id || index < 0 || index >= r.items.length) return r;
      return { id: r.id, date: r.date, items: r.items.map(function (it, i) { return i === index ? { text: it.text, done: !it.done } : it; }) };
    });
  }

  /* Exact integer percent, floored. An empty run is unknown (null), never 100%. */
  function completion(run) {
    var total = run && run.items ? run.items.length : 0;
    if (total === 0) return { done: 0, total: 0, percent: null };
    var done = run.items.filter(function (i) { return i.done; }).length;
    return { done: done, total: total, percent: Math.round(done * 100 / total) };
  }

  function removeRun(runs, id) { return runs.filter(function (r) { return r.id !== id; }); }

  function csvCell(v) {
    var s = String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    if (/[",\n\r]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function toCSV(run) {
    var rows = ['Item,Done'];
    run.items.forEach(function (i) { rows.push(csvCell(i.text) + ',' + (i.done ? 'yes' : 'no')); });
    return rows.join('\n') + '\n';
  }

  function sane(r) {
    return r && typeof r.id === 'string' && validDate(r.date) && Array.isArray(r.items) && r.items.length > 0 &&
      r.items.every(function (i) { return i && typeof i.text === 'string' && i.text.length > 0 && typeof i.done === 'boolean'; });
  }

  function serialize(state) { return JSON.stringify({ v: STORAGE_VERSION, template: state.template, runs: state.runs }); }

  /* Never throws: corrupt or unknown storage yields an empty state and ok:false. */
  function deserialize(text) {
    var empty = { template: [], runs: [] };
    if (text === null || text === undefined || text === '') return { ok: true, state: empty };
    var data;
    try { data = JSON.parse(text); } catch (e) { return { ok: false, state: empty }; }
    if (!data || data.v !== STORAGE_VERSION || !Array.isArray(data.template) || !Array.isArray(data.runs)) return { ok: false, state: empty };
    var tv = validateTemplate(data.template);
    return { ok: true, state: { template: tv.ok ? tv.items : [], runs: data.runs.filter(sane) } };
  }

  root.InvoiceCore = {
    MAX_ITEMS: MAX_ITEMS, validateTemplate: validateTemplate, startRun: startRun, toggle: toggle, completion: completion,
    removeRun: removeRun, toCSV: toCSV, serialize: serialize, deserialize: deserialize, validDate: validDate
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
