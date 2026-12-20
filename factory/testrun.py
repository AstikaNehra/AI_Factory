import json
import os
import re
import time
import unittest


class _R(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.rows = []

    def _row(self, test, res):
        m = re.match(r"test_([A-Z0-9]+)_(.*)", test._testMethodName)
        self.rows.append({"id": m.group(1) if m else "?", "name": (m.group(2) if m else test._testMethodName).replace("_", " "), "result": res})

    def addSuccess(self, t):
        super().addSuccess(t); self._row(t, "PASS")

    def addFailure(self, t, e):
        super().addFailure(t, e); self._row(t, "FAIL")

    def addError(self, t, e):
        super().addError(t, e); self._row(t, "FAIL")

    def addSkip(self, t, r):
        super().addSkip(t, r); self._row(t, "NOT_RUN (%s)" % r)


def run(root, out_json):
    suite = unittest.defaultTestLoader.discover(os.path.join(root, "tests"), top_level_dir=root)
    res = unittest.TextTestRunner(resultclass=_R, verbosity=1).run(suite)
    tot = {"run": res.testsRun, "pass": sum(1 for r in res.rows if r["result"] == "PASS"),
           "fail": sum(1 for r in res.rows if r["result"] == "FAIL"), "not_run": sum(1 for r in res.rows if r["result"].startswith("NOT_RUN"))}
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w") as f:
        json.dump({"when": time.strftime("%Y-%m-%d %H:%M:%S"), "totals": tot, "results": sorted(res.rows, key=lambda r: r["id"])}, f, indent=2)
    return 0 if res.wasSuccessful() else 1
