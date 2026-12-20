// Run with: osascript -l JavaScript tests.js /abs/path/to/core.js   (macOS JavaScriptCore, no Node needed)
ObjC.import('Foundation');
function readFile(p) {
  var s = $.NSString.stringWithContentsOfFileEncodingError($(p), $.NSUTF8StringEncoding, null);
  return ObjC.unwrap(s);
}
function run(argv) {
  (0, eval)(readFile(argv[0]));
  var C = globalThis.InvoiceCore;
  var results = [];
  function t(name, fn) {
    try { fn(); results.push({ name: name, ok: true }); }
    catch (e) { results.push({ name: name, ok: false, error: String(e) }); }
  }
  function eq(a, b, m) {
    if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error((m || '') + ' expected ' + JSON.stringify(b) + ' got ' + JSON.stringify(a));
  }
  var tpl = ['Attach timesheet', 'Check PO number', 'Send invoice', 'Log in ledger'];

  t('template trims, collapses spaces and keeps order', function () {
    var v = C.validateTemplate(['  Attach   timesheet ', 'Send invoice']); eq(v.ok, true); eq(v.items, ['Attach timesheet', 'Send invoice']);
  });
  t('template rejects empty list, empty items, duplicates (case-insensitive), too long, too many', function () {
    eq(C.validateTemplate([]).ok, false); eq(C.validateTemplate(['a', '  ']).ok, false);
    eq(C.validateTemplate(['Send', 'send']).ok, false);
    eq(C.validateTemplate([new Array(82).join('x')]).ok, false);
    var many = []; for (var i = 0; i < 31; i++) many.push('item ' + i);
    eq(C.validateTemplate(many).ok, false); eq(C.validateTemplate(many.slice(0, 30)).ok, true);
    eq(C.validateTemplate(null).ok, false);
  });
  t('startRun snapshots the template (later edits do not change past runs)', function () {
    var t0 = tpl.slice(); var r = C.startRun([], t0, 'a', '2026-12-04'); eq(r.ok, true);
    t0[0] = 'CHANGED'; eq(r.runs[0].items[0].text, 'Attach timesheet'); eq(r.runs[0].items.every(function (i) { return i.done === false; }), true);
  });
  t('startRun rejects bad date, duplicate date and invalid template', function () {
    eq(C.startRun([], tpl, 'a', '2026-02-30').ok, false); eq(C.startRun([], [], 'a', '2026-12-04').ok, false);
    var r = C.startRun([], tpl, 'a', '2026-12-04'); eq(C.startRun(r.runs, tpl, 'b', '2026-12-04').ok, false);
  });
  t('toggle flips one item immutably and ignores bad index', function () {
    var r = C.startRun([], tpl, 'a', '2026-12-04').runs; var r2 = C.toggle(r, 'a', 1);
    eq(r[0].items[1].done, false); eq(r2[0].items[1].done, true); eq(C.toggle(r, 'a', 99), r); eq(C.toggle(r, 'zzz', 0), r);
  });
  t('completion is exact floored integer percent', function () {
    var r = C.startRun([], ['a', 'b', 'c'], 'a', '2026-12-04').runs; eq(C.completion(r[0]), { done: 0, total: 3, percent: 0 });
    r = C.toggle(r, 'a', 0); eq(C.completion(r[0]).percent, 33); r = C.toggle(r, 'a', 1); eq(C.completion(r[0]).percent, 66);
    r = C.toggle(r, 'a', 2); eq(C.completion(r[0]).percent, 100);
  });
  t('completion of an empty or missing run is unknown (null), never 100', function () {
    eq(C.completion({ items: [] }).percent, null); eq(C.completion(null).percent, null);
  });
  t('toCSV quotes commas and quotes and blocks formula injection', function () {
    var r = C.startRun([], ['Send, then "confirm"', '=SUM(A1)'], 'a', '2026-12-04').runs; r = C.toggle(r, 'a', 0);
    eq(C.toCSV(r[0]), 'Item,Done\n"Send, then ""confirm""",yes\n\'=SUM(A1),no\n');
  });
  t('serialize/deserialize round trip', function () {
    var s = { template: tpl, runs: C.startRun([], tpl, 'a', '2026-12-04').runs }; var d = C.deserialize(C.serialize(s));
    eq(d.ok, true); eq(d.state, s);
  });
  t('deserialize corrupt, wrong version and null never throw', function () {
    eq(C.deserialize('{nope').ok, false); eq(C.deserialize('{"v":9,"template":[],"runs":[]}').ok, false);
    eq(C.deserialize(null).ok, true); eq(C.deserialize('[1,2]').ok, false);
  });
  t('deserialize drops malformed runs but keeps good ones', function () {
    var good = C.startRun([], tpl, 'a', '2026-12-04').runs[0];
    var d = C.deserialize(JSON.stringify({ v: 1, template: tpl, runs: [good, { id: 'x' }, { id: 'y', date: 'bad', items: [] }] }));
    eq(d.state.runs.length, 1);
  });
  t('removeRun deletes only the named run', function () {
    var r = C.startRun([], tpl, 'a', '2026-12-04').runs; r = C.startRun(r, tpl, 'b', '2026-12-11').runs;
    eq(C.removeRun(r, 'a').map(function (x) { return x.id; }), ['b']);
  });

  var failed = results.filter(function (r) { return !r.ok; }).length;
  return JSON.stringify({ total: results.length, passed: results.length - failed, failed: failed, results: results });
}
