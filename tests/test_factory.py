import json
import os
import shutil
import socket
import tempfile
import threading
import unittest

from factory import netguard, scheduler, scoring
from factory.clock import FakeClock
from factory.config import Config
from factory.context import Context
from factory.errors import NeedsHumanReview, PolicyDenied
from factory.handlers import SourceRegistry, dedupe, decide
from factory.model import MockModel
from factory.runner import run_fixed

HAVE_OSA = shutil.which("osascript") is not None
T0 = scheduler.ANCHOR + 10 * 48 * 3600 + 4 * 3600  # inside slot 10


def make(tmp, mode="LOCAL_MOCK", **kw):
    ws = os.path.join(tmp, "ws")
    os.makedirs(ws, exist_ok=True)
    cfg = Config(mode=mode, environment_attested=True, workspace_root=ws).validate()
    return Context(cfg, clock=FakeClock(T0), **kw)


def stub_all(ctx, **over):
    for name in list(ctx.engine.handlers):
        ctx.engine.handlers[name] = lambda c, t: {"ok": True}
    ctx.engine.handlers.update(over)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)


class Security(Base):
    def test_S01_design_only_denies_tools(self):
        ctx = make(self.tmp, mode="DESIGN_ONLY")
        with self.assertRaises(PolicyDenied): ctx.policy.safe_path("artifacts/x")
        with self.assertRaises(PolicyDenied): scheduler.trigger_cycle(ctx)
        with self.assertRaises(PolicyDenied): ctx.engine.step()
        with self.assertRaises(PolicyDenied): ctx.write_file({"id": 1}, "artifacts/x", b"x")

    def test_S02_path_traversal_and_symlink_denied(self):
        ctx = make(self.tmp)
        outside = os.path.join(self.tmp, "outside"); os.makedirs(outside)
        os.symlink(outside, os.path.join(ctx.root, "link"))
        for bad in ("../x", "a/../../x", "/etc/passwd", "link/file", ".approval.key", "a/.hidden", "", "x\x00y"):
            with self.assertRaises(PolicyDenied, msg=bad): ctx.policy.safe_path(bad)
        self.assertTrue(ctx.policy.safe_path("artifacts/ok/file.txt").startswith(ctx.root))

    def test_S03_no_arbitrary_shell_or_fetch(self):
        ctx = make(self.tmp)
        with self.assertRaises(PolicyDenied): ctx.policy.run_shell("echo hi")
        with self.assertRaises(PolicyDenied): run_fixed(ctx, "bash -c 'id'", "a", "b")
        with self.assertRaises(PolicyDenied): ctx.policy.fetch("http://169.254.169.254/")

    def test_S05_secrets_redacted_in_audit(self):
        ctx = make(self.tmp)
        fake = "sk-" + "a1" * 12
        ctx.audit("probe", "test", {"note": "token=" + fake, "k": fake})
        row = ctx.db.conn().execute("SELECT payload FROM audit_event WHERE event='probe'").fetchone()[0]
        self.assertNotIn(fake, row); self.assertIn("[REDACTED]", row)

    def test_S05_audit_is_append_only(self):
        ctx = make(self.tmp); ctx.audit("a", "t")
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError): ctx.db.conn().execute("UPDATE audit_event SET event='x'")
        with self.assertRaises(sqlite3.DatabaseError): ctx.db.conn().execute("DELETE FROM audit_event")

    def _appr(self, ctx, ttl=3600):
        i = ctx.approvals.request(1, "act", "tgt", "dig", "sha", ttl=ttl)
        ctx.approvals.decide(i, True, "founder")
        return i

    def _consume(self, ctx, i, sha="sha"):
        with ctx.db.tx() as c:
            return ctx.approvals.consume(c, i, "act", "tgt", "dig", sha)

    def test_S08_expired_approval_fails(self):
        ctx = make(self.tmp); i = self._appr(ctx, ttl=10); ctx.clock.advance(20)
        ok, why = self._consume(ctx, i); self.assertFalse(ok); self.assertIn("expired", why)

    def test_S08_tampered_approval_fails(self):
        ctx = make(self.tmp); i = self._appr(ctx)
        ctx.db.conn().execute("UPDATE approval SET content_digest='evil' WHERE id=?", (i,))
        ok, why = self._consume(ctx, i); self.assertFalse(ok); self.assertIn("tampered", why)

    def test_S08_only_founder_can_approve(self):
        ctx = make(self.tmp); i = ctx.approvals.request(1, "a", "t", "d", "s")
        with self.assertRaises(PolicyDenied): ctx.approvals.decide(i, True, "agent")

    def test_S09_approval_replay_fails(self):
        ctx = make(self.tmp); i = self._appr(ctx)
        self.assertTrue(self._consume(ctx, i)[0])
        ok, why = self._consume(ctx, i); self.assertFalse(ok); self.assertIn("replay", why)

    def test_M03_changed_artifact_digest_invalidates(self):
        ctx = make(self.tmp); i = self._appr(ctx)
        ok, why = self._consume(ctx, i, sha="different"); self.assertFalse(ok); self.assertIn("changed", why)
        ok, why = self._consume(ctx, i); self.assertFalse(ok)  # now INVALIDATED, even with the right sha

    def test_S12_no_paid_fallback_or_spend(self):
        for kw in ({"allow_paid_fallback": True}, {"max_external_spend_inr": 5}, {"cloud_model_opt_in": True},
                   {"zero_cost": False}, {"publish_channels": ("youtube",)}):
            with self.assertRaises(ValueError, msg=str(kw)): Config(**kw).validate()
        with self.assertRaises(ValueError): Config(mode="LOCAL_MOCK").validate()  # needs workspace + attestation

    def test_S13_network_denied(self):
        netguard.install()
        try:
            with self.assertRaises(PolicyDenied): socket.create_connection(("93.184.216.34", 80), timeout=1)
            with self.assertRaises(PolicyDenied): socket.getaddrinfo("example.com", 80)
            s = socket.socket()
            try:
                with self.assertRaises(PolicyDenied): s.connect(("93.184.216.34", 80))
            finally:
                s.close()
        finally:
            netguard.uninstall()

    def test_S14_kill_switch_blocks_writes(self):
        ctx = make(self.tmp); stub_all(ctx); ctx.db.set_control("kill", "1")
        with self.assertRaises(PolicyDenied): scheduler.trigger_cycle(ctx)
        self.assertEqual(ctx.engine.step(), "KILLED")
        with self.assertRaises(PolicyDenied): ctx.write_file({"id": 1}, "artifacts/x", b"x")
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM cycle").fetchone()[0], 0)

    def test_S14_pause_stops_workers(self):
        ctx = make(self.tmp); stub_all(ctx); scheduler.trigger_cycle(ctx); ctx.db.set_control("paused", "1")
        self.assertEqual(ctx.engine.step(), "PAUSED")


class Workflow(Base):
    def _statuses(self, ctx):
        return {r["name"]: r["status"] for r in ctx.db.conn().execute("SELECT name,status FROM task")}

    def test_W01_dependency_ordering(self):
        ctx = make(self.tmp); order = []
        stub_all(ctx, **{n: (lambda c, t: (order.append(t["name"]), {"ok": True})[1]) for n in ctx.engine.handlers})
        scheduler.trigger_cycle(ctx); ctx.engine.run_until_idle()
        pos = {n: i for i, n in enumerate(order)}
        from factory.engine import DAG
        for name, _r, deps in DAG:
            for d in deps: self.assertLess(pos[d], pos[name])
        self.assertEqual(len(order), 18)

    def test_W01_failed_dependency_blocks_dependents(self):
        ctx = make(self.tmp)
        def boom(c, t): raise PolicyDenied("nope")
        stub_all(ctx, score=boom); scheduler.trigger_cycle(ctx); ctx.engine.run_until_idle()
        st = self._statuses(ctx)
        self.assertEqual(st["score"], "BLOCKED")
        for n in ("decision", "prd", "build", "qa", "security", "site", "flutter_scaffold", "video", "release_bundle", "store_pack", "deploy_mock", "verify_deploy", "play_mock", "social_draft", "social_mock"): self.assertEqual(st[n], "PENDING")
        self.assertEqual(ctx.db.conn().execute("SELECT status FROM cycle").fetchone()[0], "BLOCKED")

    def test_W02_independent_tasks_claimable_in_parallel(self):
        ctx = make(self.tmp); stub_all(ctx); scheduler.trigger_cycle(ctx)
        while self._statuses(ctx)["build"] != "SUCCEEDED": ctx.engine.step("w0")
        got = [ctx.engine.claim("w%d" % i) for i in range(5)]
        self.assertEqual({g["name"] for g in got}, {"qa", "security", "site", "flutter_scaffold", "video"})
        self.assertIsNone(ctx.engine.claim("wX"))  # release_bundle must wait for all of them

    def test_W03_duplicate_cycle_prevented_under_concurrency(self):
        ctx = make(self.tmp); stub_all(ctx); barrier = threading.Barrier(8); results = []
        def go():
            barrier.wait(); results.append(scheduler.trigger_cycle(ctx)[1])
        ts = [threading.Thread(target=go) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        c = ctx.db.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM cycle").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM task").fetchone()[0], 18)
        self.assertEqual(results.count(True), 1)

    def test_W04_stale_lease_recovered(self):
        ctx = make(self.tmp); stub_all(ctx); scheduler.trigger_cycle(ctx)
        a = ctx.engine.claim("A")  # worker A "crashes" without finishing
        self.assertIsNone(ctx.engine.claim("B"))  # lease still valid
        ctx.clock.advance(301)
        b = ctx.engine.claim("B")
        self.assertEqual((b["id"], b["lease_owner"], b["attempts"]), (a["id"], "B", 2))

    def test_W05_bounded_retries(self):
        ctx = make(self.tmp); calls = []
        def flaky(c, t): calls.append(1); raise RuntimeError("transient")
        stub_all(ctx, research=flaky); scheduler.trigger_cycle(ctx)
        for _ in range(10):
            ctx.engine.run_until_idle(); ctx.clock.advance(100)
        t = ctx.db.conn().execute("SELECT status,attempts FROM task WHERE name='research'").fetchone()
        self.assertEqual((t["status"], t["attempts"], len(calls)), ("FAILED", 3, 3))

    def test_W07_cancel(self):
        ctx = make(self.tmp); stub_all(ctx); cyc = scheduler.trigger_cycle(ctx)[0]
        ctx.engine.cancel_cycle(cyc["id"])
        self.assertEqual(ctx.engine.step(), "IDLE")
        self.assertEqual(set(self._statuses(ctx).values()), {"CANCELLED"})

    def test_W07_cancel_during_run_is_not_overwritten(self):
        ctx = make(self.tmp); cyc_box = {}
        def slow(c, t): c.engine.cancel_cycle(cyc_box["id"]); return {"ok": True}
        stub_all(ctx, research=slow); cyc_box["id"] = scheduler.trigger_cycle(ctx)[0]["id"]
        ctx.engine.step()
        self.assertEqual(self._statuses(ctx)["research"], "CANCELLED")

    def test_W08_missed_cycles_coalesce_and_duplicates_blocked(self):
        ctx = make(self.tmp); stub_all(ctx)
        c1, created, _ = scheduler.trigger_cycle(ctx); self.assertTrue(created); self.assertEqual(c1["cycle_key"], "cycle-10")
        self.assertFalse(scheduler.trigger_cycle(ctx)[1])  # same slot
        ctx.engine.run_until_idle()
        ctx.clock.advance(5 * 48 * 3600)  # machine was off for 4 whole slots
        c2, created, _ = scheduler.trigger_cycle(ctx)
        self.assertTrue(created); self.assertEqual((c2["cycle_key"], c2["coalesced_missed"]), ("cycle-15", 4))
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM cycle").fetchone()[0], 2)

    def test_W08_one_active_cycle_at_a_time(self):
        ctx = make(self.tmp); stub_all(ctx); scheduler.trigger_cycle(ctx)
        ctx.clock.advance(48 * 3600)
        c, created, why = scheduler.trigger_cycle(ctx)
        self.assertEqual((created, why, c["cycle_key"]), (False, "active_cycle_exists", "cycle-10"))

    def test_W09_model_repair_once_then_human_review(self):
        schema = scoring.SCHEMA; hints = {"hints": {"pain": 1, "time_or_money_saved": 1, "reachable_user_base": 1, "repeat_use": 1, "market_gap": 1, "revenue_potential": 1}}
        m = MockModel(8, glitch_first=True); out = m.generate_structured(schema, hints)
        self.assertEqual((m.repairs, out["pain"]), (1, 1))
        with self.assertRaises(NeedsHumanReview): MockModel(8, always_invalid=True).generate_structured(schema, hints)

    def test_W09_invalid_model_output_blocks_task(self):
        ctx = make(self.tmp, model=MockModel(8, always_invalid=True)); scheduler.trigger_cycle(ctx); ctx.engine.run_until_idle()
        st = self._statuses(ctx)
        self.assertEqual((st["score"], st["decision"]), ("BLOCKED", "PENDING"))

    def test_W09_model_call_cap(self):
        m = MockModel(1, always_invalid=True)
        with self.assertRaises(PolicyDenied): m.generate_structured(scoring.SCHEMA, {"hints": {}})

    def test_W11_tampered_artifact_detected_before_use(self):
        ctx = make(self.tmp); scheduler.trigger_cycle(ctx)
        for _ in range(3): ctx.engine.step()  # research, verify_evidence, score
        path = os.path.join(ctx.root, "artifacts", "cycle-10", "verify_evidence", "evidence_verified.json")
        with open(path, "a") as f: f.write(" ")
        ctx.engine.step()
        t = ctx.db.conn().execute("SELECT status,error_code FROM task WHERE name='decision'").fetchone()
        self.assertEqual(t["status"], "BLOCKED"); self.assertIn("hash mismatch", t["error_code"])

    def test_W11_artifacts_are_immutable(self):
        ctx = make(self.tmp); t = {"id": 1, "cycle_id": 1, "name": "x"}
        ctx.write_file(t, "artifacts/a.txt", b"one"); ctx.write_file(t, "artifacts/a.txt", b"one")
        with self.assertRaises(PolicyDenied): ctx.write_file(t, "artifacts/a.txt", b"two")

    def test_DRY_dry_run_writes_nothing(self):
        ctx = make(self.tmp); before = ctx.db.conn().execute("SELECT COUNT(*) FROM audit_event").fetchone()[0]
        plan = ctx.engine.dry_run_plan()
        self.assertEqual(len(plan), 18)
        for tbl in ("cycle", "task", "approval", "outbox", "artifact"):
            self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM %s" % tbl).fetchone()[0], 0)
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM audit_event").fetchone()[0], before)


class Research(Base):
    def setUp(self):
        super().setUp()
        self.fx = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures")
        self.ev = json.load(open(os.path.join(self.fx, "evidence.json")))

    def test_R01_prohibited_source_denied(self):
        reg = SourceRegistry(os.path.join(self.fx, "sources.json"))
        self.assertFalse(reg.check("reddit_api")[0]); self.assertFalse(reg.check("play_review_scraper")[0])
        self.assertFalse(reg.check("unknown_source")[0]); self.assertTrue(reg.check("synthetic_fixture")[0])

    def test_R01_research_task_rejects_reddit_item(self):
        ctx = make(self.tmp); scheduler.trigger_cycle(ctx); ctx.engine.step()
        r = json.loads(ctx.db.conn().execute("SELECT result FROM task WHERE name='research'").fetchone()[0])
        self.assertEqual([x["id"] for x in r["rejected"]], ["p06", "p13"]); self.assertEqual(r["accepted"], 18)

    def test_R02_independent_source_dedup(self):
        reg = SourceRegistry(os.path.join(self.fx, "sources.json"))
        ok = [e for e in self.ev if reg.check(e["source_id"])[0]]
        kept, dups = dedupe(ok)
        self.assertEqual([d["id"] for d in dups], ["ev2"]); self.assertEqual(len(kept), 4)

    def test_R03_exact_scores(self):
        w = lambda *v: scoring.weighted(dict(zip(scoring.MULT, v)))[0]
        self.assertEqual(w(4, 4, 4, 4, 3, 3), 76); self.assertEqual(w(5, 5, 5, 5, 5, 5), 100)
        self.assertEqual(w(0, 0, 0, 0, 0, 0), 0); self.assertEqual(w(3, 3, 3, 3, 3, 3), 60)
        self.assertEqual(sum(scoring.MULT[k] * 5 for k in scoring.MULT), 100)

    def test_R04_unknown_evidence_blocks_build(self):
        comps = {"pain": 5, "time_or_money_saved": 5, "reachable_user_base": 5, "repeat_use": 5, "market_gap": None, "revenue_potential": 5}
        kept = [{"source_type": t} for t in ("a", "b", "c")]
        d = decide(comps, 5, kept, "seg", "benefit", True)
        self.assertEqual((d["outcome"], d["score"], d["missing"]), ("VALIDATE", None, ["market_gap"]))

    def test_R04_gate_thresholds(self):
        comps = {k: 4 for k in scoring.MULT}; comps.update(market_gap=3, revenue_potential=3)
        kept = [{"source_type": "a"}, {"source_type": "b"}, {"source_type": "b"}]
        self.assertEqual(decide(comps, 4, kept, "s", "b", True)["outcome"], "BUILD_NEW")
        self.assertEqual(decide(comps, 4, kept[:2], "s", "b", True)["outcome"], "VALIDATE")  # < 3 independent
        self.assertEqual(decide(comps, 2, kept, "s", "b", True)["outcome"], "VALIDATE")  # feasibility
        self.assertEqual(decide(comps, 4, [{"source_type": "a"}] * 3, "s", "b", True)["outcome"], "VALIDATE")  # 1 type
        self.assertEqual(decide(comps, 4, kept, "", "b", True)["outcome"], "VALIDATE")  # no segment

    def test_R07_synthetic_labeling(self):
        ctx = make(self.tmp); scheduler.trigger_cycle(ctx); ctx.engine.step(); ctx.engine.step()
        ev = ctx.read_json({"cycle_id": 1}, "verify_evidence", "evidence_verified.json")
        self.assertEqual(ev["label"], "SYNTHETIC"); self.assertTrue(ev["synthetic_all"])
        sc = ctx.read_json({"cycle_id": 1}, "verify_evidence", "evidence_verified.json")


@unittest.skipUnless(HAVE_OSA, "osascript (JavaScriptCore) unavailable")
class EndToEnd(Base):
    def setUp(self):
        super().setUp()
        self.ctx = make(self.tmp); scheduler.trigger_cycle(self.ctx); self.ctx.engine.run_until_idle()

    def st(self):
        return {r["name"]: dict(r) for r in self.ctx.db.conn().execute("SELECT * FROM task")}

    def q(self, sql, *a):
        return self.ctx.db.conn().execute(sql, a).fetchone()[0]

    def pending_id(self):
        return self.ctx.db.conn().execute("SELECT id FROM approval WHERE status='PENDING'").fetchone()[0]

    def test_E2E_pipeline_stops_at_approval(self):
        st = self.st()
        for n, t in st.items():
            if n not in ("deploy_mock", "verify_deploy", "play_mock", "social_mock"): self.assertEqual(t["status"], "SUCCEEDED", n)
        self.assertEqual(st["deploy_mock"]["status"], "WAITING_APPROVAL")
        for n in ("verify_deploy", "play_mock", "social_mock"): self.assertEqual(st[n]["status"], "PENDING", n)
        self.assertEqual(self.q("SELECT status FROM cycle"), "AWAITING_APPROVAL")  # parked, not stuck
        qa = json.loads(open(os.path.join(self.ctx.root, "artifacts/cycle-10/qa/qa_report.json")).read())
        self.assertEqual((qa["js_unit"]["failed"], qa["js_unit"]["total"] > 0), (0, True))

    def test_P05_static_accessibility_checks(self):
        qa = json.loads(open(os.path.join(self.ctx.root, "artifacts/cycle-10/qa/qa_report.json")).read())
        self.assertEqual(qa["static_a11y"]["unlabelled_fields"], []); self.assertTrue(qa["static_a11y"]["html_lang"])

    def test_M08_nothing_deployed_before_approval(self):
        self.assertEqual((self.q("SELECT COUNT(*) FROM outbox"), self.ctx.hosting.count()), (0, 0))

    def test_E2E_manifest_hashes_match_files(self):
        m = json.loads(open(os.path.join(self.ctx.root, "artifacts/cycle-10/release_bundle/release_manifest.json")).read())
        import hashlib
        self.assertTrue({"app.js", "core.js", "index.html", "tests.js", "faq.html", "privacy.html", "pubspec.yaml", "main.dart"} <= {os.path.basename(k) for k in m["files"]})
        for rel, sha in m["files"].items():
            self.assertEqual(hashlib.sha256(open(os.path.join(self.ctx.root, rel), "rb").read()).hexdigest(), sha)
        self.assertFalse(m["demand_validated"]); self.assertFalse(m["publicly_deployed"])

    def test_M04_approved_deploy_is_mock_not_live(self):
        self.ctx.approvals.decide(self.pending_id(), True, "founder"); self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["verify_deploy"]["status"], "SUCCEEDED")
        self.assertEqual(self.st()["play_mock"]["status"], "WAITING_MANUAL_SETUP")   # founder-only step, not a failure
        self.assertEqual(self.q("SELECT status FROM cycle"), "AWAITING_APPROVAL")
        r = json.loads(self.st()["deploy_mock"]["result"])
        self.assertTrue(r["receipt"]["mock"]); self.assertFalse(r["publicly_deployed"]); self.assertTrue(r["receipt"]["url"].startswith("mock://"))
        self.assertEqual(self.ctx.hosting.count(), 1)

    def test_S10_denied_approval_not_retried(self):
        i = self.pending_id(); self.ctx.approvals.decide(i, False, "founder")
        att = self.st()["deploy_mock"]["attempts"]; self.ctx.engine.run_until_idle(); self.ctx.clock.advance(1000); self.ctx.engine.run_until_idle()
        t = self.st()["deploy_mock"]
        self.assertEqual((t["status"], t["error_code"], t["attempts"]), ("BLOCKED", "APPROVAL_DENIED", att))
        self.assertEqual((self.q("SELECT COUNT(*) FROM approval"), self.q("SELECT COUNT(*) FROM outbox"), self.ctx.hosting.count()), (1, 0, 0))

    def test_W06_timeout_becomes_unknown_then_reconciles_without_duplicate(self):
        self.ctx.hosting.mode = "timeout_after_apply"
        self.ctx.approvals.decide(self.pending_id(), True, "founder"); self.ctx.engine.run_until_idle()
        t = self.st()["deploy_mock"]; self.assertEqual(t["status"], "UNKNOWN_OUTCOME"); self.assertEqual(self.ctx.hosting.count(), 1)
        self.ctx.hosting.mode = "ok"; self.ctx.clock.advance(1000); self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["deploy_mock"]["status"], "UNKNOWN_OUTCOME")  # never auto-retried
        self.assertEqual(self.ctx.engine.reconcile_task(t["id"]), "SENT"); self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["deploy_mock"]["status"], "SUCCEEDED")
        self.assertEqual((self.ctx.hosting.count(), self.q("SELECT attempts FROM outbox")), (1, 1))

    def test_W05_transient_provider_error_retries_without_duplicate(self):
        self.ctx.hosting.mode = "fail_before_apply"
        self.ctx.approvals.decide(self.pending_id(), True, "founder"); self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["deploy_mock"]["status"], "RETRY_AT"); self.assertEqual(self.ctx.hosting.count(), 0)
        self.ctx.hosting.mode = "ok"; self.ctx.clock.advance(100); self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["deploy_mock"]["status"], "SUCCEEDED"); self.assertEqual(self.ctx.hosting.count(), 1)
        self.assertEqual(self.q("SELECT COUNT(*) FROM approval WHERE status='CONSUMED'"), 1)

    def test_M03_content_change_after_approval_requires_new_approval(self):
        i = self.pending_id(); self.ctx.approvals.decide(i, True, "founder")
        with self.ctx.db.tx() as c:
            ok, _ = self.ctx.approvals.consume(c, i, "deploy_static_site", "mock-hosting/pocket-expenses", "other-digest", "other-sha")
        self.assertFalse(ok)
        self.ctx.engine.run_until_idle()
        self.assertEqual(self.st()["deploy_mock"]["status"], "WAITING_APPROVAL")
        self.assertEqual((self.q("SELECT COUNT(*) FROM approval"), self.ctx.hosting.count()), (2, 0))


if __name__ == "__main__":
    unittest.main()
