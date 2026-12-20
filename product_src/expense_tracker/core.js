/* Expense Tracker core logic. Pure functions, no DOM, no network. Amounts are integer paise. */
(function (root) {
  'use strict';
  var CATEGORIES = ['Food', 'Transport', 'Bills', 'Shopping', 'Health', 'Other'];
  var STORAGE_VERSION = 1;

  function parseAmount(input) {
    if (typeof input === 'number') input = String(input);
    if (typeof input !== 'string') return null;
    var s = input.trim().replace(/,/g, '');
    var m = /^(\d{1,9})(?:\.(\d{1,2}))?$/.exec(s);
    if (!m) return null;
    var minor = parseInt(m[1], 10) * 100 + (m[2] ? parseInt((m[2] + '0').slice(0, 2), 10) : 0);
    return minor > 0 ? minor : null;
  }

  function formatAmount(minor) {
    var whole = Math.floor(minor / 100);
    var frac = String(minor % 100);
    if (frac.length < 2) frac = '0' + frac;
    return String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + frac;
  }

  function validDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
    if (!m) return false;
    var y = +m[1], mo = +m[2], d = +m[3];
    var dt = new Date(Date.UTC(y, mo - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
  }

  function validateExpense(input) {
    var errors = {};
    var amount = parseAmount(input && input.amount);
    if (amount === null) errors.amount = 'Enter an amount above 0, up to 2 decimals.';
    var category = input && input.category;
    if (CATEGORIES.indexOf(category) === -1) errors.category = 'Choose a category.';
    var date = input && input.date;
    if (!validDate(date)) errors.date = 'Enter a valid date (YYYY-MM-DD).';
    var note = (input && typeof input.note === 'string' ? input.note : '').trim();
    if (note.length > 200) errors.note = 'Note must be 200 characters or fewer.';
    var ok = Object.keys(errors).length === 0;
    return { ok: ok, errors: errors, value: ok ? { amount: amount, category: category, date: date, note: note } : null };
  }

  var counter = 0;
  function defaultId() {
    counter += 1;
    return 'e' + Date.now().toString(36) + counter.toString(36);
  }

  function addExpense(list, input, id) {
    var v = validateExpense(input);
    if (!v.ok) return { ok: false, errors: v.errors, list: list };
    var item = { id: id || defaultId(), amount: v.value.amount, category: v.value.category, date: v.value.date, note: v.value.note };
    return { ok: true, errors: {}, list: list.concat([item]) };
  }

  function removeExpense(list, id) {
    return list.filter(function (e) { return e.id !== id; });
  }

  function inMonth(e, month) { return !month || e.date.slice(0, 7) === month; }

  function total(list, month) {
    return list.filter(function (e) { return inMonth(e, month); })
      .reduce(function (sum, e) { return sum + e.amount; }, 0);
  }

  function totalsByCategory(list, month) {
    var out = {};
    list.filter(function (e) { return inMonth(e, month); }).forEach(function (e) {
      out[e.category] = (out[e.category] || 0) + e.amount;
    });
    return out;
  }

  function csvCell(v) {
    var s = String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; /* block spreadsheet formula injection */
    if (/[",\n\r]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function toCSV(list) {
    var rows = ['date,category,amount,note'];
    list.slice().sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; })
      .forEach(function (e) {
        rows.push([e.date, e.category, formatAmount(e.amount), e.note].map(csvCell).join(','));
      });
    return rows.join('\n') + '\n';
  }

  function serialize(list) { return JSON.stringify({ v: STORAGE_VERSION, expenses: list }); }

  function sane(e) {
    return e && typeof e.id === 'string' && Number.isInteger(e.amount) && e.amount > 0 &&
      CATEGORIES.indexOf(e.category) !== -1 && validDate(e.date) && typeof e.note === 'string';
  }

  /* Never throws: corrupt or unknown storage yields an empty list and ok:false. */
  function deserialize(text) {
    if (text === null || text === undefined || text === '') return { ok: true, list: [], migrated: false };
    var data;
    try { data = JSON.parse(text); } catch (err) { return { ok: false, list: [], migrated: false }; }
    var migrated = false;
    if (Array.isArray(data)) { data = { v: 1, expenses: data }; migrated = true; } /* legacy v0: bare array */
    if (!data || data.v !== STORAGE_VERSION || !Array.isArray(data.expenses)) return { ok: false, list: [], migrated: false };
    return { ok: true, list: data.expenses.filter(sane), migrated: migrated };
  }

  root.ExpenseCore = {
    CATEGORIES: CATEGORIES, parseAmount: parseAmount, formatAmount: formatAmount, validDate: validDate,
    validateExpense: validateExpense, addExpense: addExpense, removeExpense: removeExpense,
    total: total, totalsByCategory: totalsByCategory, toCSV: toCSV, serialize: serialize, deserialize: deserialize
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
