"""Research helpers: tokenizing, near-duplicate detection, clustering, evidence-derived scoring inputs,
founder idea intake, and a demand estimator that refuses to invent numbers. Deterministic; no model, no network."""
import hashlib
import json
import re

STOP = set("a an and are as at be but by can do for from has have how i if in is it its me my not of on or so that the their this to up we what when which with you your".split())
NEAR_DUP = 0.6
RECUR = {"daily": 5, "weekly": 4, "monthly": 3, "rarely": 1}


def tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}


def jaccard(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def dedupe_evidence(items):
    """Two-stage: same independence_group, then near-duplicate text (Jaccard >= 0.6). Keeps first seen."""
    kept, dups = [], []
    seen_groups = {}
    for e in items:
        tk = tokens(e["pain"])
        if e["independence_group"] in seen_groups:
            dups.append({"id": e["id"], "of": seen_groups[e["independence_group"]], "reason": "same independence group"})
            continue
        hit = next((k for k in kept if jaccard(tk, tokens(k["pain"])) >= NEAR_DUP), None)
        if hit:
            dups.append({"id": e["id"], "of": hit["id"], "reason": "near-duplicate text (jaccard>=%.1f)" % NEAR_DUP})
            continue
        kept.append(e)
        seen_groups[e["independence_group"]] = e["id"]
    return kept, dups


def cluster(items, clusters):
    """Rule-based JTBD clustering by keyword hits (stand-in for a model). Ties go to the first cluster."""
    out = {cid: [] for cid in clusters}
    unassigned = []
    for e in items:
        tk = tokens(e["pain"] + " " + e.get("workaround", ""))
        best, score = None, 0
        for cid, c in clusters.items():
            s = len(tk & set(c["keywords"]))
            if s > score:
                best, score = cid, s
        (out[best] if best else unassigned).append(e)
    return out, unassigned


def derive(items):
    """Evidence-derived components. Unknown recurrence -> None (never guessed)."""
    if not items:
        return {"pain": None, "repeat_use": None}
    pain = max(0, min(5, round(sum(e["strength"] for e in items) / len(items))))
    rec = [RECUR.get(e.get("recurrence")) for e in items]
    repeat = None if any(r is None for r in rec) else round(sum(rec) / len(rec))
    return {"pain": pain, "repeat_use": repeat}


# ---- founder idea intake ------------------------------------------------------------------
REQUIRED = ("title", "pain", "audience")


def fingerprint(text):
    return hashlib.sha256(" ".join(sorted(tokens(text))).encode()).hexdigest()[:16]


def intake_idea(ctx, fields, clusters=None):
    """Store a founder idea. Never skips the evidence gate: status is NEW (needs validation), DUPLICATE or REJECTED."""
    ctx.policy.check_write("idea intake")
    missing = [k for k in REQUIRED if not str(fields.get(k, "")).strip()]
    if missing:
        return {"status": "REJECTED", "reason": "missing required fields: " + ", ".join(missing)}
    c = ctx.db.conn()
    tk = tokens(fields["title"] + " " + fields["pain"])
    for r in c.execute("SELECT id,title,pain FROM idea"):
        if jaccard(tk, tokens(r["title"] + " " + r["pain"])) >= NEAR_DUP:
            ctx.audit("idea_duplicate", "founder", {"of": r["id"]})
            return {"status": "DUPLICATE", "of_idea": r["id"]}
    match = None
    for cid, cl in (clusters or {}).items():
        if len(tk & set(cl["keywords"])) >= 2:
            match = cid
    with ctx.db.tx() as cx:
        cur = cx.execute("INSERT INTO idea(title,pain,audience,workaround,desired_outcome,urgency,constraints,source,status,fingerprint,created_at)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (fields["title"], fields["pain"], fields["audience"], fields.get("workaround"), fields.get("desired_outcome"),
                          fields.get("urgency"), fields.get("constraints"), "founder", "NEW", fingerprint(fields["title"] + fields["pain"]), ctx.clock.now()))
        ctx.db.audit("idea_added", "founder", {"id": cur.lastrowid}, cx)
    return {"status": "NEW", "id": cur.lastrowid, "matches_cluster": match,
            "next": "needs independent evidence before it can pass the build gate (founder opinion is one evidence item)"}


# ---- demand estimate ----------------------------------------------------------------------
def demand_estimate(inputs):
    """Each stage is None unless the caller supplies a number AND a basis string. No invented figures."""
    out = {"label": "ESTIMATE_STRUCTURE_ONLY"}
    for stage in ("search_proxy", "serviceable_market", "reachable_users", "adoption_rate", "expected_conversion"):
        v = inputs.get(stage)
        if isinstance(v, dict) and v.get("value") is not None and v.get("basis"):
            out[stage] = {"value": v["value"], "basis": v["basis"]}
        else:
            out[stage] = None  # unknown, not zero
    trend = inputs.get("trend_index")
    out["trend"] = ({"relative_index": trend, "label": "RELATIVE_INDEX_NOT_SEARCH_VOLUME"} if trend is not None else None)
    known = [k for k in ("search_proxy", "serviceable_market", "reachable_users", "adoption_rate", "expected_conversion") if out[k]]
    out["confidence"] = "NONE" if not known else ("LOW" if len(known) < 4 else "MODERATE")
    out["note"] = "unknown stages stay null; do not multiply nulls into a market size"
    return out
