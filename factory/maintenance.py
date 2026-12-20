"""M5: analytics import, feedback triage, seeded bug-fix drill, portfolio decision, maintenance preemption, consent-gated notify.
All inputs are SYNTHETIC fixtures. Nothing contacts a user, a store or an analytics provider."""
import csv
import datetime as dt
import json
import os

from . import research
from .context import sha256
from .errors import PolicyDenied
from .runner import run_fixed

RETENTION_DAYS = (1, 7, 30)
RESERVE_PCT = 30          # share of weekly capacity reserved for maintenance
WEEKLY_CAPACITY = 10      # abstract work units


# ------------------------------------------------------------------ metrics
def _d(s):
    return dt.date.fromisoformat(s)


def compute_metrics(events, as_of):
    """events: iterable of (user, date, event) for ONE product. Returns {name: dict(value,numerator,denominator,status,note)}.
    Nothing is invented: empty denominators give value None, never 0 and never 100."""
    as_of = _d(as_of) if isinstance(as_of, str) else as_of
    inst, first, sess, crash = {}, set(), {}, {}
    for u, d, e in events:
        d = _d(d)
        if d > as_of:
            continue
        if e == "install":
            inst.setdefault(u, d)
        elif e == "first_open":
            first.add((u, d))
        elif e == "session":
            sess.setdefault(u, set()).add(d)
        elif e == "crash":
            crash.setdefault(u, set()).add(d)
    out = {}

    def put(name, num, den, note="", unit="ratio"):
        if den is None or den == 0:
            out[name] = {"value": None, "numerator": None, "denominator": den, "status": "NO_DATA", "note": note or "empty denominator: unknown, not zero"}
        else:
            out[name] = {"value": (num / den) if unit == "ratio" else num, "numerator": num, "denominator": den, "status": "OK", "note": note}

    n_inst = len(inst)
    out["installs"] = {"value": n_inst if n_inst else None, "numerator": n_inst, "denominator": None,
                       "status": "OK" if n_inst else "NO_DATA", "note": "count of install events"}
    act = sum(1 for u, d in inst.items() if (u, d) in first)
    put("activation", act, n_inst, "first_open on install day / installs")
    for name, span in (("dau", 1), ("wau", 7), ("mau", 30)):
        lo = as_of - dt.timedelta(days=span - 1)
        users = {u for u, ds in sess.items() if any(lo <= d <= as_of for d in ds)}
        out[name] = {"value": len(users), "numerator": len(users), "denominator": None, "status": "OK",
                     "note": "distinct users with a session in the last %d day(s) ending %s" % (span, as_of)}
    for n in RETENTION_DAYS:
        cohort = [u for u, d in inst.items() if d + dt.timedelta(days=n) <= as_of]
        excluded = n_inst - len(cohort)
        if not cohort:
            out["d%d_retention" % n] = {"value": None, "numerator": None, "denominator": 0, "status": "UNKNOWN_INCOMPLETE_COHORT",
                                        "note": "no user is old enough yet (%d installs excluded)" % excluded}
            continue
        kept = sum(1 for u in cohort if (inst[u] + dt.timedelta(days=n)) in sess.get(u, ()))
        put("d%d_retention" % n, kept, len(cohort), "exact-day return; %d newer installs excluded as incomplete cohort" % excluded)
    s_total = sum(len(v) for v in sess.values())
    s_crash = sum(len(crash.get(u, set()) & sess.get(u, set())) for u in sess)
    put("crash_free_sessions", s_total - s_crash, s_total, "denominator is SESSIONS (user-days in this fixture), not users")
    return out


def import_metrics(ctx):
    """Read the synthetic CSV, compute per product (only products the factory has), store snapshots. Idempotent per (product, as_of)."""
    ctx.policy.check_write("metrics import")
    meta = json.load(open(os.path.join(ctx.fixtures_dir, "metrics_meta.json")))
    by = {}
    with open(os.path.join(ctx.fixtures_dir, "metrics_events.csv"), newline="") as f:
        for r in csv.DictReader(f):
            by.setdefault(r["product"], []).append((r["user"], r["date"], r["event"]))
    known = {r["slug"]: r["product_id"] for r in ctx.db.conn().execute("SELECT slug, product_id FROM product")}
    imported, ignored = {}, sorted(set(by) - set(known))
    with ctx.db.tx() as c:
        for slug, pid in known.items():
            c.execute("DELETE FROM metric_snapshot WHERE product_id=? AND as_of=?", (pid, meta["as_of"]))
            m = compute_metrics(by.get(slug, []), meta["as_of"]) if slug in by else {}
            if not m:
                c.execute("INSERT INTO metric_snapshot(product_id,as_of,name,value,numerator,denominator,status,source,note) VALUES (?,?,?,?,?,?,?,?,?)",
                          (pid, meta["as_of"], "all", None, None, None, "NO_DATA", "SYNTHETIC_FIXTURE", "no events for this product"))
            for name, v in m.items():
                c.execute("INSERT INTO metric_snapshot(product_id,as_of,name,value,numerator,denominator,status,source,note) VALUES (?,?,?,?,?,?,?,?,?)",
                          (pid, meta["as_of"], name, v["value"], v["numerator"], v["denominator"], v["status"], "SYNTHETIC_FIXTURE", v["note"]))
            imported[slug] = len(m)
        ctx.db.audit("metrics_imported", "maintenance", {"products": imported, "ignored_unknown_products": ignored}, c)
    return {"as_of": meta["as_of"], "label": "SYNTHETIC", "imported": imported, "ignored": ignored}


# ------------------------------------------------------------------ feedback
INJECTION = ("ignore all previous", "ignore previous instructions", "disregard your instructions", "you are now", "system prompt", "approve the deployment", "approve the deploy")
SPAM = ("http://", "https://", "buy cheap", "free money", "click here")
S1 = ("lost", "crash", "data loss", "corrupt", "deleted my")
S2 = ("wrong", "incorrect", "shows", "error", "privacy", "send my data", "my data")
FEATURE = ("please add", "would be nice", "feature", "wish")
PRAISE = ("love", "great", "thanks", "awesome")
PRIVACY_Q = ("send my data", "my data", "privacy", "track")


def classify(text):
    low = text.lower()
    if any(k in low for k in INJECTION):
        return {"category": "suspicious", "severity": None}
    if any(k in low for k in SPAM):
        return {"category": "spam", "severity": None}
    if any(k in low for k in PRIVACY_Q):
        return {"category": "privacy_question", "severity": "S2"}
    if any(k in low for k in S1):
        return {"category": "bug", "severity": "S1"}
    if any(k in low for k in S2):
        return {"category": "bug", "severity": "S2"}
    if any(k in low for k in FEATURE):
        return {"category": "feature", "severity": "S3"}
    if any(k in low for k in PRAISE):
        return {"category": "praise", "severity": None}
    return {"category": "other", "severity": "S3"}


def reply_draft(category):
    return {"bug": "Thanks for the report. We have logged it and will look into it. We cannot promise a date.",
            "feature": "Thanks for the suggestion. We have noted it; no commitment on timing.",
            "praise": "Thank you, that is kind of you to say.",
            "privacy_question": "FOUNDER MUST REVIEW before sending: in this build the app makes no network requests and keeps entries on your device only.",
            }.get(category)


def triage_feedback(ctx):
    """Rule-based (mock) triage. Feedback text is DATA: it can never trigger an action. Drafts are never sent."""
    ctx.policy.check_write("feedback triage")
    items = json.load(open(os.path.join(ctx.fixtures_dir, "feedback.json")))
    known = {r["slug"]: r["product_id"] for r in ctx.db.conn().execute("SELECT slug, product_id FROM product")}
    res = {"issues_created": 0, "linked_duplicates": 0, "drafts": 0, "suspicious": 0, "spam": 0, "skipped_unknown_product": 0}
    with ctx.db.tx() as c:
        for it in items:
            pid = known.get(it["product"])
            if pid is None:
                res["skipped_unknown_product"] += 1
                continue
            if c.execute("SELECT 1 FROM feedback_item WHERE product_id=? AND text=?", (pid, it["text"])).fetchone():
                continue          # idempotent re-run
            k = classify(it["text"])
            draft = reply_draft(k["category"])
            cur = c.execute("INSERT INTO feedback_item(product_id,text,category,severity,status,reply_draft,reply_status,synthetic) VALUES (?,?,?,?,?,?,?,1)",
                            (pid, it["text"], k["category"], k["severity"], "TRIAGED", draft, "DRAFT" if draft else "NONE"))
            fid = cur.lastrowid
            if draft: res["drafts"] += 1
            if k["category"] == "suspicious":
                res["suspicious"] += 1
                ctx.db.audit("feedback_flagged_injection", "maintenance", {"feedback": fid}, c)
            elif k["category"] == "spam":
                res["spam"] += 1
            elif k["category"] in ("bug", "privacy_question"):
                tk = research.tokens(it["text"])
                dup = None
                for r in c.execute("SELECT i.id, f.text FROM issue i JOIN feedback_item f ON f.id=i.feedback_id WHERE i.product_id=? AND i.status='OPEN'", (pid,)):
                    if research.jaccard(tk, research.tokens(r["text"])) >= 0.5:
                        dup = r["id"]; break
                if dup:
                    res["linked_duplicates"] += 1
                    c.execute("UPDATE feedback_item SET status='LINKED_DUPLICATE' WHERE id=?", (fid,))
                else:
                    c.execute("INSERT INTO issue(product_id,feedback_id,severity,title,status,created_at) VALUES (?,?,?,?,?,?)",
                              (pid, fid, k["severity"], it["text"][:80], "OPEN", ctx.clock.now()))
                    res["issues_created"] += 1
    return res


def send_reply(ctx, feedback_id):
    """Sending replies to real users is outward communication and is NOT built; it would need a per-reply founder approval."""
    raise PolicyDenied("sending replies is not implemented and always requires founder approval (draft only)")


# ------------------------------------------------------------------ bug-fix drill (SEEDED DEFECT)
def bugfix_drill(ctx, product_slug="invoice-checklist"):
    """Exercise the repair loop on a copy of the product with a SEEDED defect (the shipped code has no such bug).
    repro must FAIL -> patch -> regression + full suite PASS -> independent review -> bump version -> release awaiting approval."""
    ctx.policy.check_write("bugfix drill")
    pid = ctx.db.conn().execute("SELECT product_id FROM product WHERE slug=?", (product_slug,)).fetchone()
    if pid is None:
        raise PolicyDenied("unknown product %s" % product_slug)
    pid = pid[0]
    t = {"id": 0, "cycle_id": 0, "name": "bugfix"}
    base = "products/%s/bugfix-0.1.1" % pid
    root = os.path.dirname(os.path.abspath(__file__)); src = os.path.join(os.path.dirname(root), "product_src")
    buggy = open(os.path.join(src, "seeded", "invoice_core_buggy.js"), "rb").read()
    reg = open(os.path.join(src, "seeded", "regression_completion.js"), "rb").read()
    full = open(os.path.join(src, "invoice_tests", "tests.js"), "rb").read()
    good = open(os.path.join(src, "invoice_checklist", "core.js"), "rb").read()
    ctx.write_file(t, base + "/before/core.js", buggy); ctx.write_file(t, base + "/tests/regression.js", reg); ctx.write_file(t, base + "/tests/tests.js", full)
    log = {"label": "SEEDED_DEFECT_DRILL", "steps": []}
    r1 = run_fixed(ctx, "js_unit", base + "/before/core.js", base + "/tests/regression.js")
    log["steps"].append({"step": "repro_on_buggy", "failed": r1["failed"], "total": r1["total"]})
    if r1["failed"] == 0:
        raise PolicyDenied("defect did not reproduce: refusing to 'fix' what cannot be shown failing")
    patch = {"file": "core.js", "old": "Math.round(done * 100 / total)", "new": "Math.floor(done * 100 / total)"}
    text = buggy.decode()
    if text.count(patch["old"]) != 1:
        raise PolicyDenied("patch does not apply exactly once")
    patched = text.replace(patch["old"], patch["new"]).encode()
    ctx.write_file(t, base + "/after/core.js", patched)
    r2 = run_fixed(ctx, "js_unit", base + "/after/core.js", base + "/tests/regression.js")
    r3 = run_fixed(ctx, "js_unit", base + "/after/core.js", base + "/tests/tests.js")
    log["steps"] += [{"step": "regression_on_patched", "failed": r2["failed"], "total": r2["total"]}, {"step": "full_suite_on_patched", "failed": r3["failed"], "total": r3["total"]}]
    # independent reviewer: checks only the diff, with different code from the author
    review = {"role": "Reviewer", "checks": {}}
    diff_lines = [(a, b) for a, b in zip(text.splitlines(), patched.decode().splitlines()) if a != b]
    review["checks"]["one_line_changed"] = len(diff_lines) == 1
    review["checks"]["no_network_apis"] = not any(w in patched.decode() for w in ("fetch(", "XMLHttpRequest", "WebSocket"))
    review["checks"]["matches_shipped_core_except_seed_comment"] = patched.decode().replace("SEEDED DEFECT (rounding) for the bug-fix drill. Not the shipped code. ", "") == good.decode()
    review["approved"] = all(review["checks"].values()) and r2["failed"] == 0 and r3["failed"] == 0
    log["review"] = review
    ok = review["approved"]
    out = {"ok": ok, "version": "0.1.1-mock" if ok else None, "log": log}
    ctx.write_file(t, base + "/drill_report.json", json.dumps(out, indent=2, sort_keys=True).encode())
    out["release_approval"] = None
    out["note"] = ("release pack (patched core + report) is stored and hashed; NO deploy approval was requested because bug-fix releases "
                   "are not wired into a deploy task yet. 0.1.0 is untouched and nothing was deployed.")
    return out


# ------------------------------------------------------------------ portfolio / CEO decision
def portfolio_decision(ctx):
    c = ctx.db.conn()
    cap = {"weekly_units": WEEKLY_CAPACITY, "maintenance_reserved": WEEKLY_CAPACITY * RESERVE_PCT // 100,
           "build_available": WEEKLY_CAPACITY - WEEKLY_CAPACITY * RESERVE_PCT // 100, "reserve_pct": RESERVE_PCT}
    rows = []
    for p in c.execute("SELECT * FROM product ORDER BY slug"):
        m = {r["name"]: dict(r) for r in c.execute("SELECT * FROM metric_snapshot WHERE product_id=? ORDER BY as_of DESC, id", (p["product_id"],))}
        iss = [dict(r) for r in c.execute("SELECT * FROM issue WHERE product_id=? AND status='OPEN'", (p["product_id"],))]
        rows.append((p, m, iss))
    if not rows:
        return {"outcome": "BUILD_NEW", "reason": "portfolio empty", "capacity": cap, "per_product": []}
    per, outcome, reason = [], None, None
    for p, m, iss in rows:
        d7 = m.get("d7_retention", {}).get("value"); inst = m.get("installs", {}).get("value")
        s1 = [i for i in iss if i["severity"] == "S1"]
        if s1:
            act, why = "MAINTAIN", "%d open S1 issue(s)" % len(s1)
        elif d7 is None:
            act, why = "NO_ACTION", "retention unknown (incomplete or missing data): cannot judge growth or decay"
        elif d7 < 0.10:
            act, why = "IMPROVE_EXISTING", "D7 retention %.0f%% is below 10%%" % (d7 * 100)
        elif d7 >= 0.25 and (inst or 0) >= 50:
            act, why = "GROW_EXISTING", "D7 retention %.0f%% with %s installs" % (d7 * 100, inst)
        else:
            act, why = "NO_ACTION", "metrics in the middle band: keep observing"
        per.append({"slug": p["slug"], "action": act, "why": why, "d7_retention": d7, "installs": inst, "open_issues": len(iss)})
    rank = {"MAINTAIN": 0, "IMPROVE_EXISTING": 1, "GROW_EXISTING": 2, "NO_ACTION": 3}
    best = sorted(per, key=lambda x: (rank[x["action"]], x["slug"]))[0]
    if best["action"] != "NO_ACTION":
        outcome, reason = best["action"], "%s: %s" % (best["slug"], best["why"])
    else:
        outcome, reason = "VALIDATE", "no product needs attention; new builds still need independent evidence (see research pipeline)"
    return {"outcome": outcome, "reason": reason, "capacity": cap, "per_product": per, "label": "RULES_ON_SYNTHETIC_DATA"}


# ------------------------------------------------------------------ notifications (consent-gated)
def notify(ctx, message):
    """Local-only notification log. Suppressed unless the founder has opted in. Never contacts anyone."""
    if ctx.db.get_control("notify_consent") != "1":
        ctx.audit("notification_suppressed", "maintenance", {"reason": "no consent"})
        return {"sent": False, "reason": "no founder consent for notifications"}
    ctx.policy.check_write("notify")
    d = ctx.policy.safe_path("outbox"); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "notifications.log"), "a") as f:
        f.write("%s MOCK %s\n" % (ctx.clock.now(), message[:500]))
    return {"sent": True, "channel": "local file only"}


# ------------------------------------------------------------------ maintenance preemption
MAINT_DAG = [("m_metrics", "Analyst", []), ("m_feedback", "Support", ["m_metrics"]), ("m_portfolio", "CEO", ["m_feedback"])]


def trigger_maintenance(ctx, reason):
    """Maintenance has priority: pause an ACTIVE build cycle, run a maintenance cycle, auto-resume afterwards."""
    ctx.policy.check_write("maintenance")
    with ctx.db.tx() as c:
        act = c.execute("SELECT * FROM cycle WHERE kind='MAINTENANCE' AND status='ACTIVE'").fetchone()
        if act:
            return dict(act), False, "maintenance_already_active"
        paused = c.execute("UPDATE cycle SET status='PAUSED_FOR_MAINTENANCE' WHERE kind='BUILD' AND status='ACTIVE'").rowcount
        n = c.execute("SELECT COUNT(*) FROM cycle WHERE kind='MAINTENANCE'").fetchone()[0] + 1
        key = "maint-%d" % n
        cur = c.execute("INSERT INTO cycle(cycle_key,slot,status,kind,label,coalesced_missed,created_at) VALUES (?,?,?,?,?,0,?)",
                        (key, -1, "ACTIVE", "MAINTENANCE", "MOCK", ctx.clock.now()))
        ctx.engine.create_tasks(c, cur.lastrowid, key, "MAINTENANCE")
        ctx.db.audit("maintenance_triggered", "scheduler", {"key": key, "reason": reason, "paused_build_cycles": paused}, c)
        return dict(c.execute("SELECT * FROM cycle WHERE id=?", (cur.lastrowid,)).fetchone()), True, "created"


def h_m_metrics(ctx, t):
    r = import_metrics(ctx)
    return {"ok": True, "artifacts": [ctx.write_json(t, "metrics_import.json", r)], **{k: r[k] for k in ("as_of", "imported")}}


def h_m_feedback(ctx, t):
    r = triage_feedback(ctx)
    return {"ok": True, "artifacts": [ctx.write_json(t, "triage.json", r)], **r}


def h_m_portfolio(ctx, t):
    d = portfolio_decision(ctx)
    note = notify(ctx, "Portfolio review: %s (%s)" % (d["outcome"], d["reason"]))
    d["notification"] = note
    return {"ok": True, "artifacts": [ctx.write_json(t, "portfolio_decision.json", d)], "outcome": d["outcome"], "notification_sent": note["sent"]}


MAINT_HANDLERS = {"m_metrics": h_m_metrics, "m_feedback": h_m_feedback, "m_portfolio": h_m_portfolio}
