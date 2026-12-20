/* DOM glue for the expense tracker. Writes text via textContent only. Local storage only. */
(function () {
  'use strict';
  var C = window.ExpenseCore;
  var KEY = 'expense_tracker_v1';
  var list = [];
  var $ = function (id) { return document.getElementById(id); };

  function load() {
    var text = null;
    try { text = window.localStorage.getItem(KEY); } catch (e) { /* storage unavailable: run in memory */ }
    var r = C.deserialize(text);
    list = r.list;
    if (!r.ok) status('Saved data was unreadable and was ignored.');
  }

  function save() {
    try { window.localStorage.setItem(KEY, C.serialize(list)); }
    catch (e) { status('Could not save: storage is unavailable. Data will be lost on reload.'); }
  }

  function status(msg) { $('status').textContent = msg; }

  function today() {
    var d = new Date();
    var m = String(d.getMonth() + 1).padStart(2, '0');
    var day = String(d.getDate()).padStart(2, '0');
    return d.getFullYear() + '-' + m + '-' + day;
  }

  function cell(tr, text) { var td = document.createElement('td'); td.textContent = text; tr.appendChild(td); return td; }

  function render() {
    var month = $('month').value;
    var body = $('rows');
    body.textContent = '';
    var shown = list.filter(function (e) { return !month || e.date.slice(0, 7) === month; })
      .sort(function (a, b) { return a.date < b.date ? 1 : -1; });
    $('empty').hidden = shown.length > 0;
    shown.forEach(function (e) {
      var tr = document.createElement('tr');
      cell(tr, e.date); cell(tr, e.category); cell(tr, C.formatAmount(e.amount)); cell(tr, e.note);
      var td = document.createElement('td');
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = 'Delete';
      b.setAttribute('aria-label', 'Delete expense of ' + C.formatAmount(e.amount) + ' on ' + e.date);
      b.addEventListener('click', function () { list = C.removeExpense(list, e.id); save(); render(); status('Expense deleted.'); });
      td.appendChild(b); tr.appendChild(td);
      body.appendChild(tr);
    });
    $('total').textContent = C.formatAmount(C.total(list, month));
    var cats = C.totalsByCategory(list, month);
    var ul = $('cats');
    ul.textContent = '';
    Object.keys(cats).sort().forEach(function (k) {
      var li = document.createElement('li');
      li.textContent = k + ': ' + C.formatAmount(cats[k]);
      ul.appendChild(li);
    });
  }

  function showErrors(errors) {
    ['amount', 'category', 'date', 'note'].forEach(function (f) {
      var el = $('err-' + f);
      el.textContent = errors[f] || '';
      $(f).setAttribute('aria-invalid', errors[f] ? 'true' : 'false');
    });
  }

  function init() {
    var sel = $('category');
    C.CATEGORIES.forEach(function (c) { var o = document.createElement('option'); o.value = c; o.textContent = c; sel.appendChild(o); });
    $('date').value = today();
    load();
    $('form').addEventListener('submit', function (ev) {
      ev.preventDefault();
      var r = C.addExpense(list, { amount: $('amount').value, category: $('category').value, date: $('date').value, note: $('note').value });
      showErrors(r.errors);
      if (!r.ok) { status('Please fix the highlighted fields.'); return; }
      list = r.list; save();
      $('amount').value = ''; $('note').value = '';
      render(); status('Expense added.');
      $('amount').focus();
    });
    $('month').addEventListener('change', render);
    $('export').addEventListener('click', function () { $('export-out').value = C.toCSV(list); $('export-out').hidden = false; status('CSV ready below. Select all and copy.'); });
    $('clear').addEventListener('click', function () {
      if ($('clear').dataset.armed !== '1') { $('clear').dataset.armed = '1'; $('clear').textContent = 'Click again to delete ALL data'; return; }
      list = []; save(); render(); $('clear').dataset.armed = '0'; $('clear').textContent = 'Delete all data'; status('All data deleted.');
    });
    render();
  }
  document.addEventListener('DOMContentLoaded', init);
})();
