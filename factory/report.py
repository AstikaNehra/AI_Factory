import json
import os

PLANNED = {
    "S01": "mode denies tools", "S02": "path traversal and symlink escape", "S03": "no arbitrary shell",
    "S05": "no secrets in logs", "S08": "expired or tampered approval", "S09": "approval replay", "S10": "denied action not retried",
    "S11": "unknown quota fails closed", "S12": "no paid fallback", "S13": "network off",
    "S14": "kill switch", "W01": "dependency ordering", "W02": "parallel independent jobs", "W03": "duplicate cycle prevention",
    "W04": "lease recovery", "W05": "bounded retries", "W06": "unknown outcome reconciliation", "W07": "cancel",
    "W08": "missed cycles coalesce", "W09": "invalid model output", "W10": "maintenance preemption and auto-resume",
    "W11": "artifact hash validation", "R01": "prohibited source denied", "R02": "independent-source dedup",
    "R03": "exact score", "R04": "unknown blocks build", "R07": "synthetic labeling", "E2E": "pipeline to approval, deploy (mock)",
    "M03": "digest-bound approval", "M04": "submitted vs live separation", "M08": "no real deployment",
    "P05": "invalid input and accessibility (JS tests + static a11y)", "P04": "offline persistence (browser)",
}
NOT_BUILT = ["S06", "S07", "S15", "P01", "P02", "P03", "P06", "P07", "P08", "P09", "P10", "P11", "MED05", "MED06", "MED09", "MED10"]
NOT_RUN_TOOLS = ["Flutter analyze/test/build_apk (no SDK; scaffold UNVERIFIED)", "Astro build (Python static generator used instead)",
                 "FFmpeg/TTS/audio (silent Swift/AVFoundation video)", "Lighthouse", "real LLM (Ollama)", "PostgreSQL/FastAPI/Alembic",
                 "real hosting/Play/social/analytics connectors", "encrypted backups", "automated rollback execution", "sending replies to users",
                 "legal/privacy review (founder + counsel)", "Twilio-policy confirmation (user)"]


def build(ctx, test_json=None):
    c = ctx.db.conn()
    L = ["# Status report (MOCK prototype)", "", "Everything below is MOCK or SYNTHETIC unless it says REAL_LOCAL_RUN.", ""]
    cyc = c.execute("SELECT * FROM cycle ORDER BY id DESC LIMIT 1").fetchone()
    if cyc:
        L += ["## Latest cycle: %s  status=%s  label=%s  coalesced_missed=%s" % (cyc["cycle_key"], cyc["status"], cyc["label"], cyc["coalesced_missed"]), "",
              "| task | role | status | attempts | note |", "|---|---|---|---|---|"]
        for t in c.execute("SELECT * FROM task WHERE cycle_id=? ORDER BY id", (cyc["id"],)):
            L.append("| %s | %s | %s | %s | %s |" % (t["name"], t["role"], t["status"], t["attempts"], t["error_code"] or ""))
        L += ["", "## Artifacts (sha256)"]
        for a in c.execute("SELECT relpath, sha256 FROM artifact ORDER BY relpath"):
            L.append("- `%s` %s" % (a["relpath"], a["sha256"][:16]))
        L += ["", "## Approvals"]
        for a in c.execute("SELECT id, action, target, status FROM approval ORDER BY created_at"):
            L.append("- %s %s -> %s : **%s**" % (a["id"], a["action"], a["target"], a["status"]))
        L += ["", "## Outbox (MOCK provider)"]
        for o in c.execute("SELECT idem_key, status, attempts, receipt FROM outbox"):
            L.append("- %s status=%s attempts=%s receipt=%s" % (o["idem_key"], o["status"], o["attempts"], o["receipt"]))
        L += ["", "**Deployment state: NOT publicly deployed. Mock receipts only.**"]
    else:
        L.append("No cycle has run yet.")
    if test_json and os.path.exists(test_json):
        with open(test_json) as f:
            tr = json.load(f)
        L += ["", "## Test matrix (actual run %s)" % tr["when"], "", "| id | result | name |", "|---|---|---|"]
        for r in tr["results"]:
            L.append("| %s | %s | %s |" % (r["id"], r["result"], r["name"]))
        L += ["", "Totals: %s" % tr["totals"], "", "Test ids not built: " + ", ".join(NOT_BUILT), "", "NOT_RUN / blocked tooling: " + "; ".join(NOT_RUN_TOOLS)]
    return "\n".join(L) + "\n"
