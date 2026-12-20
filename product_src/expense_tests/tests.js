// Run with: osascript -l JavaScript tests.js /abs/path/to/core.js   (macOS JavaScriptCore, no Node needed)
ObjC.import('Foundation');
function readFile(p) {
  var s = $.NSString.stringWithContentsOfFileEncodingError($(p), $.NSUTF8StringEncoding, null);
  return ObjC.unwrap(s);
}
function run(argv) {
  (0, eval)(readFile(argv[0]));
  var C = globalThis.ExpenseCore;
  var results = [];
  function t(name, fn) {
    try { fn(); results.push({ name: name, ok: true }); }
    catch (e) { results.push({ name: name, ok: false, error: String(e) }); }
  }
  function eq(a, b, m) {
    if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error((m || '') + ' expected ' + JSON.stringify(b) + ' got ' + JSON.stringify(a));
  }
  var good = { amount: '120.50', category: 'Food', date: '2026-12-01', note: 'lunch' };

  t('parseAmount accepts plain, decimals and commas', function () {
    eq(C.parseAmount('12.5'), 1250); eq(C.parseAmount('1,234.50'), 123450); eq(C.parseAmount('7'), 700); eq(C.parseAmount(' 0.05 '), 5);
  });
  t('parseAmount rejects zero, negative, junk, 3 decimals, empty', function () {
    ['0', '0.00', '-5', 'abc', '1.234', '', '1e3', '12.', null, undefined].forEach(function (v) { eq(C.parseAmount(v), null, String(v)); });
  });
  t('formatAmount groups thousands and pads paise', function () {
    eq(C.formatAmount(5), '0.05'); eq(C.formatAmount(123450), '1,234.50'); eq(C.formatAmount(100000000), '1,000,000.00');
  });
  t('validateExpense returns field errors for bad input', function () {
    var r = C.validateExpense({ amount: 'x', category: 'Nope', date: '2026-02-30', note: '' });
    eq(r.ok, false); eq(Object.keys(r.errors).sort(), ['amount', 'category', 'date']);
  });
  t('validateExpense rejects note over 200 chars', function () {
    var long = new Array(202).join('a');
    eq(C.validateExpense({ amount: '1', category: 'Food', date: '2026-01-01', note: long }).errors.note !== undefined, true);
  });
  t('addExpense stores integer paise and keeps list immutable', function () {
    var base = []; var r = C.addExpense(base, good, 'id1');
    eq(r.ok, true); eq(base.length, 0); eq(r.list[0], { id: 'id1', amount: 12050, category: 'Food', date: '2026-12-01', note: 'lunch' });
  });
  t('addExpense with invalid input leaves list unchanged', function () {
    var r = C.addExpense([], { amount: '', category: 'Food', date: '2026-12-01' }); eq(r.ok, false); eq(r.list.length, 0);
  });
  t('generated ids are unique', function () {
    var l = []; for (var i = 0; i < 50; i++) l = C.addExpense(l, good).list;
    var ids = {}; l.forEach(function (e) { ids[e.id] = 1; }); eq(Object.keys(ids).length, 50);
  });
  t('removeExpense removes only that id', function () {
    var l = C.addExpense(C.addExpense([], good, 'a').list, good, 'b').list; eq(C.removeExpense(l, 'a').map(function (e) { return e.id; }), ['b']);
  });
  t('totals by category and by month are exact', function () {
    var l = [];
    l = C.addExpense(l, { amount: '10.10', category: 'Food', date: '2026-11-30' }, '1').list;
    l = C.addExpense(l, { amount: '20.20', category: 'Food', date: '2026-12-01' }, '2').list;
    l = C.addExpense(l, { amount: '5', category: 'Bills', date: '2026-12-02' }, '3').list;
    eq(C.total(l), 3530); eq(C.total(l, '2026-12'), 2520);
    eq(C.totalsByCategory(l, '2026-12'), { Food: 2020, Bills: 500 });
  });
  t('toCSV escapes quotes and commas', function () {
    var l = C.addExpense([], { amount: '3', category: 'Food', date: '2026-01-02', note: 'a "b", c' }, 'x').list;
    eq(C.toCSV(l), 'date,category,amount,note\n2026-01-02,Food,3.00,"a ""b"", c"\n');
  });
  t('toCSV blocks formula injection', function () {
    var l = C.addExpense([], { amount: '3', category: 'Food', date: '2026-01-02', note: '=HYPERLINK("x")' }, 'x').list;
    eq(C.toCSV(l).split('\n')[1].indexOf("\"'=HYPERLINK") !== -1, true);
  });
  t('serialize/deserialize round trip', function () {
    var l = C.addExpense([], good, 'a').list; var r = C.deserialize(C.serialize(l)); eq(r.ok, true); eq(r.list, l);
  });
  t('deserialize corrupt JSON never throws and returns empty', function () {
    var r = C.deserialize('{not json'); eq(r.ok, false); eq(r.list, []);
  });
  t('deserialize migrates legacy bare array and drops malformed rows', function () {
    var legacy = JSON.stringify([{ id: 'a', amount: 100, category: 'Food', date: '2026-01-01', note: '' }, { id: 'bad', amount: -1 }]);
    var r = C.deserialize(legacy); eq(r.ok, true); eq(r.migrated, true); eq(r.list.length, 1);
  });
  t('deserialize treats empty storage as empty list', function () { eq(C.deserialize(null).list, []); });

  var failed = results.filter(function (r) { return !r.ok; }).length;
  return JSON.stringify({ total: results.length, passed: results.length - failed, failed: failed, results: results });
}
