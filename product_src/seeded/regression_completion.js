// Regression test for the "67 percent when 2 of 3 done" report. usage: osascript -l JavaScript regression_completion.js /abs/core.js
ObjC.import('Foundation');
function readFile(p) { return ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError($(p), $.NSUTF8StringEncoding, null)); }
function run(argv) {
  (0, eval)(readFile(argv[0]));
  var C = globalThis.InvoiceCore, results = [];
  function t(name, fn) { try { fn(); results.push({ name: name, ok: true }); } catch (e) { results.push({ name: name, ok: false, error: String(e) }); } }
  function eq(a, b) { if (a !== b) throw new Error('expected ' + b + ' got ' + a); }
  function pct(done, total) { var items = []; for (var i = 0; i < total; i++) items.push({ text: 'x' + i, done: i < done }); return C.completion({ items: items }).percent; }
  t('2 of 3 done is 66 (floored), not 67', function () { eq(pct(2, 3), 66); });
  t('1 of 3 done is 33', function () { eq(pct(1, 3), 33); });
  t('199 of 200 done never rounds up to 100', function () { eq(pct(199, 200), 99); });
  t('all done is exactly 100 and none done is 0', function () { eq(pct(3, 3), 100); eq(pct(0, 3), 0); });
  var failed = results.filter(function (r) { return !r.ok; }).length;
  return JSON.stringify({ total: results.length, passed: results.length - failed, failed: failed, results: results });
}
