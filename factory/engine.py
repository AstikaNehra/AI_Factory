import json
import random

from .errors import (GateNotRun, ManualSetupRequired, NeedsHumanReview, PolicyDenied, TransientError, UnknownOutcome, WaitingApproval)
from . import outbox

DAG = [
    ("research", "Research", []),
    ("verify_evidence", "Research", ["research"]),
    ("score", "CEO", ["verify_evidence"]),
    ("decision", "CEO", ["score"]),
    ("prd", "Product", ["decision"]),
    ("build", "Developer", ["prd"]),
    ("qa", "QA", ["build"]),
    ("security", "Security", ["build"]),
    ("site", "Web", ["build"]),
    ("flutter_scaffold", "Developer", ["build"]),
    ("video", "Marketing", ["build"]),
    ("release_bundle", "Release", ["qa", "security", "site", "flutter_scaffold"]),
    ("store_pack", "Release", ["release_bundle", "video"]),
    ("deploy_mock", "Release", ["release_bundle"]),
    ("verify_deploy", "Verifier", ["deploy_mock"]),
    ("play_mock", "Release", ["store_pack", "verify_deploy"]),
    ("social_draft", "Marketing", ["store_pack", "video"]),
    ("social_mock", "Marketing", ["social_draft", "verify_deploy"]),
]
LEASE_SECS = 300


def _maint_dag():
    from .maintenance import MAINT_DAG
    return MAINT_DAG


class Engine:
    def __init__(self, ctx):
        self.ctx = ctx
        from .handlers import HANDLERS
        self.handlers = dict(HANDLERS)
        from .maintenance import MAINT_HANDLERS
        self.handlers.update(MAINT_HANDLERS)

    def create_tasks(self, conn, cycle_id, key, kind="BUILD"):
        for name, role, deps in (DAG if kind == "BUILD" else _maint_dag()):
            conn.execute("INSERT INTO task(cycle_id,name,role,deps,status,idempotency_key,updated_at) VALUES (?,?,?,?,?,?,?)",
                         (cycle_id, name, role, json.dumps(deps), "PENDING", "%s:%s" % (key, name), self.ctx.clock.now()))

    def dry_run_plan(self):
        """No writes. Shows what a cycle would do."""
        return [{"task": n, "role": r, "depends_on": d} for n, r, d in DAG]

    # --- claiming ---------------------------------------------------------
    def claim(self, worker_id):
        ctx, now = self.ctx, self.ctx.clock.now()
        with ctx.db.tx() as c:
            rows = c.execute("""
                SELECT t.* FROM task t JOIN cycle y ON y.id=t.cycle_id WHERE y.status IN ('ACTIVE','AWAITING_APPROVAL') AND (
                  t.status='PENDING'
                  OR (t.status='RETRY_AT' AND t.retry_at<=?)
                  OR (t.status='RUNNING' AND t.lease_until<?)
                  OR (t.status='WAITING_APPROVAL' AND EXISTS
                      (SELECT 1 FROM approval a WHERE a.task_id=t.id AND a.status='APPROVED'))
                  OR (t.status='WAITING_MANUAL_SETUP' AND EXISTS
                      (SELECT 1 FROM control k WHERE k.k='manual_done:'||t.id AND k.v='1'))
                  OR (t.status='WAITING_APPROVAL' AND NOT EXISTS
                      (SELECT 1 FROM approval a WHERE a.task_id=t.id AND a.status IN ('PENDING','APPROVED')))
                ) ORDER BY t.id""", (now, now)).fetchall()
            for t in rows:
                if not all(c.execute("SELECT status FROM task WHERE cycle_id=? AND name=?", (t["cycle_id"], d)).fetchone()["status"]
                           == "SUCCEEDED" for d in json.loads(t["deps"])):
                    continue
                bump = 0 if t["status"] in ("WAITING_APPROVAL", "WAITING_MANUAL_SETUP") else 1
                c.execute("UPDATE task SET status='RUNNING', lease_owner=?, lease_until=?, attempts=attempts+?, "
                          "retry_at=NULL, updated_at=? WHERE id=?", (worker_id, now + LEASE_SECS, bump, now, t["id"]))
                ctx.db.audit("task_claimed", worker_id, {"task": t["name"], "recovered_stale_lease": t["status"] == "RUNNING"}, c)
                return dict(c.execute("SELECT * FROM task WHERE id=?", (t["id"],)).fetchone())
        return None

    # --- executing --------------------------------------------------------
    def _finish(self, t, status, error=None, result=None):
        with self.ctx.db.tx() as c:
            # guard: a cancelled task stays cancelled even if its worker finishes later
            c.execute("UPDATE task SET status=?, error_code=?, result=?, lease_owner=NULL, updated_at=? "
                      "WHERE id=? AND status IN ('RUNNING','VERIFYING')",
                      (status, error, json.dumps(result, default=str) if result is not None else None,
                       self.ctx.clock.now(), t["id"]))
            self.ctx.db.audit("task_" + status.lower(), "engine", {"task": t["name"], "error": error}, c)

    def _retry_or_fail(self, t, err):
        if t["attempts"] > self.ctx.cfg.max_retries:
            self._finish(t, "FAILED", "RETRIES_EXHAUSTED: %s" % err)
            return
        delay = min(60, 2 ** t["attempts"]) + random.Random(t["id"] * 1000 + t["attempts"]).uniform(0, 1)
        with self.ctx.db.tx() as c:
            c.execute("UPDATE task SET status='RETRY_AT', retry_at=?, error_code=?, lease_owner=NULL "
                      "WHERE id=? AND status='RUNNING'", (self.ctx.clock.now() + delay, str(err)[:200], t["id"]))

    def verify(self, res):
        if not isinstance(res, dict) or res.get("ok") is not True:
            return False, "result not ok"
        for rel in res.get("artifacts", []):
            try:
                self.ctx.read_file(rel)
            except PolicyDenied as e:
                return False, str(e)
        return True, "ok"

    def execute(self, t):
        ctx = self.ctx
        ctx.model.begin_task()
        try:
            res = self.handlers[t["name"]](ctx, t)
        except WaitingApproval as e:
            with ctx.db.tx() as c:
                c.execute("UPDATE task SET status='WAITING_APPROVAL', error_code=?, lease_owner=NULL WHERE id=? AND status='RUNNING'",
                          (str(e)[:200], t["id"]))
        except ManualSetupRequired as e:
            with ctx.db.tx() as c:
                c.execute("UPDATE task SET status='WAITING_MANUAL_SETUP', error_code=?, lease_owner=NULL WHERE id=? AND status='RUNNING'",
                          (str(e)[:200], t["id"]))
                ctx.db.audit("manual_setup_required", "engine", {"task": t["name"], "what": str(e)[:200]}, c)
        except PolicyDenied as e:
            self._finish(t, "BLOCKED", "POLICY_DENIED: %s" % e)
        except GateNotRun as e:
            self._finish(t, "BLOCKED", "NOT_RUN: %s" % e)
        except NeedsHumanReview as e:
            self._finish(t, "BLOCKED", "NEEDS_HUMAN_REVIEW: %s" % e)
        except UnknownOutcome as e:
            self._finish(t, "UNKNOWN_OUTCOME", str(e))
        except Exception as e:  # noqa: bounded retry for everything else
            self._retry_or_fail(t, "%s: %s" % (type(e).__name__, e))
        else:
            with ctx.db.tx() as c:
                c.execute("UPDATE task SET status='VERIFYING' WHERE id=? AND status='RUNNING'", (t["id"],))
            ok, why = self.verify(res)
            self._finish(t, "SUCCEEDED" if ok else "FAILED", None if ok else "VERIFY_FAILED: %s" % why, res)
        self._update_cycle(t["cycle_id"])

    def _update_cycle(self, cycle_id):
        with self.ctx.db.tx() as c:
            st = [r[0] for r in c.execute("SELECT status FROM task WHERE cycle_id=?", (cycle_id,))]
            cur = c.execute("SELECT status FROM cycle WHERE id=?", (cycle_id,)).fetchone()[0]
            if cur not in ("ACTIVE", "AWAITING_APPROVAL"):
                return
            new = None
            if all(s == "SUCCEEDED" for s in st):
                new = "COMPLETE"
            elif any(s in ("FAILED", "BLOCKED") for s in st):
                new = "BLOCKED"
            elif ("WAITING_APPROVAL" in st or "WAITING_MANUAL_SETUP" in st) and not any(s in ("RUNNING", "VERIFYING", "RETRY_AT") for s in st):
                done = {r["name"] for r in c.execute("SELECT name FROM task WHERE cycle_id=? AND status='SUCCEEDED'", (cycle_id,))}
                runnable = [r for r in c.execute("SELECT deps FROM task WHERE cycle_id=? AND status='PENDING'", (cycle_id,))
                            if all(d in done for d in json.loads(r["deps"]))]
                new = "AWAITING_APPROVAL" if not runnable else "ACTIVE"
            elif cur == "AWAITING_APPROVAL":
                new = "ACTIVE"
            if new and new != cur:
                c.execute("UPDATE cycle SET status=? WHERE id=?", (new, cycle_id))
                if new in ("COMPLETE", "BLOCKED") and c.execute("SELECT kind FROM cycle WHERE id=?", (cycle_id,)).fetchone()[0] == "MAINTENANCE":
                    n = c.execute("UPDATE cycle SET status='ACTIVE' WHERE status='PAUSED_FOR_MAINTENANCE'").rowcount
                    self.ctx.db.audit("build_cycles_resumed", "engine", {"count": n}, c)
                self.ctx.db.audit("cycle_" + new.lower(), "engine", {"cycle_id": cycle_id}, c)

    def step(self, worker_id="worker-1"):
        if self.ctx.policy.kill_active():
            return "KILLED"
        if self.ctx.policy.paused():
            return "PAUSED"
        self.ctx.policy.require_tools()
        self.ctx.poll_mock_quotas()
        t = self.claim(worker_id)
        if t is None:
            return "IDLE"
        self.execute(t)
        return "RAN"

    def run_until_idle(self, worker_id="worker-1", max_steps=100):
        for _ in range(max_steps):
            if self.step(worker_id) != "RAN":
                break

    # --- operator actions ---------------------------------------------------
    def cancel_cycle(self, cycle_id):
        with self.ctx.db.tx() as c:
            c.execute("UPDATE task SET status='CANCELLED', lease_owner=NULL WHERE cycle_id=? "
                      "AND status NOT IN ('SUCCEEDED','FAILED')", (cycle_id,))
            c.execute("UPDATE cycle SET status='CANCELLED' WHERE id=?", (cycle_id,))
            self.ctx.db.audit("cycle_cancelled", "founder", {"cycle_id": cycle_id}, c)

    def mark_manual_done(self, task_id):
        """Founder confirms they did a manual step (e.g. first Play Console upload). Audited."""
        t = self.ctx.db.conn().execute("SELECT status FROM task WHERE id=?", (task_id,)).fetchone()
        if t is None or t["status"] != "WAITING_MANUAL_SETUP":
            raise PolicyDenied("task %s is not waiting for manual setup" % task_id)
        self.ctx.db.set_control("manual_done:%d" % task_id, "1")
        self.ctx.audit("manual_setup_confirmed", "founder", {"task": task_id})

    def reconcile_task(self, task_id):
        """Resolve an UNKNOWN_OUTCOME task by asking the (mock) provider, then re-queue it."""
        c = self.ctx.db.conn()
        t = c.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
        if t is None or t["status"] != "UNKNOWN_OUTCOME":
            raise PolicyDenied("task is not UNKNOWN_OUTCOME")
        key = c.execute("SELECT idem_key FROM outbox WHERE status='UNKNOWN_OUTCOME' ORDER BY id DESC LIMIT 1").fetchone()[0]
        outcome = outbox.reconcile(self.ctx, key, self.ctx.hosting)
        with self.ctx.db.tx() as cx:
            cx.execute("UPDATE task SET status='PENDING', error_code=NULL WHERE id=?", (task_id,))
            self.ctx.db.audit("task_requeued_after_reconcile", "founder", {"task": task_id, "outbox": outcome}, cx)
        return outcome
