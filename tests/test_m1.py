import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import unittest

from factory import backup, scheduler
from factory.clock import FakeClock
from factory.config import Config
from factory.context import Context
from factory.dashboard import make_server
from factory.errors import PolicyDenied
from tests.test_factory import Base, make, stub_all


class Client:
    def __init__(self, srv):
        self.port = srv.server_address[1]
        self.cookie = None

    def req(self, method, path, body=None, headers=None, host=None):
        h = {"Host": host or "127.0.0.1:%d" % self.port}
        if self.cookie:
            h["Cookie"] = self.cookie
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode()
        sc = r.getheader("Set-Cookie")
        if sc:
            self.cookie = sc.split(";")[0]
        out = (r.status, data, dict(r.getheaders()))
        c.close()
        return out

    def login(self, token):
        return self.req("POST", "/login", "token=" + token, {"Content-Type": "application/x-www-form-urlencoded"})

    def csrf(self):
        return json.loads(self.req("GET", "/api/v1/session")[1])["csrf"]


class Dash(Base):
    def setUp(self):
        super().setUp()
        self.ctx = make(self.tmp)
        self.srv = make_server(self.ctx, 0)
        t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.c = Client(self.srv)

    def authed(self):
        self.assertEqual(self.c.login(self.srv.token)[0], 302)
        return self.c.csrf()

    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_token_file_is_0600(self):
        mode = os.stat(os.path.join(self.ctx.root, ".dashboard_token")).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_unauthenticated_denied(self):
        self.assertEqual(self.c.req("GET", "/api/v1/cycles")[0], 401)
        self.assertEqual(self.c.req("GET", "/")[0], 302)
        self.assertEqual(self.c.req("POST", "/api/v1/pause", "")[0], 401)
        self.assertEqual(self.c.req("GET", "/api/v1/health")[0], 200)

    def test_bad_token_and_lockout(self):
        for _ in range(5):
            self.assertEqual(self.c.login("wrong")[0], 401)
        self.assertEqual(self.c.login(self.srv.token)[0], 429)  # locked even for correct token

    def test_host_header_rebinding_defense(self):
        s, _, _ = self.c.req("GET", "/api/v1/health", host="evil.example.com")
        self.assertEqual(s, 403)

    def test_csrf_required_on_mutation(self):
        self.authed()
        self.assertEqual(self.c.req("POST", "/api/v1/pause", "")[0], 403)
        self.assertEqual(self.c.req("POST", "/api/v1/pause", "", {"X-CSRF-Token": "nope"})[0], 403)
        self.assertFalse(self.ctx.policy.paused())

    def test_pause_with_csrf_and_cookie_flags(self):
        st, _, h = self.c.login(self.srv.token)
        self.assertIn("HttpOnly", h["Set-Cookie"]); self.assertIn("SameSite=Strict", h["Set-Cookie"])
        csrf = self.c.csrf()
        self.assertEqual(self.c.req("POST", "/api/v1/pause", "", {"X-CSRF-Token": csrf})[0], 200)
        self.assertTrue(self.ctx.policy.paused())

    def test_session_expiry(self):
        self.authed()
        self.ctx.clock.advance(3601)
        self.assertEqual(self.c.req("GET", "/api/v1/cycles")[0], 401)

    def test_cycle_post_idempotency_and_dry_run_default(self):
        csrf = self.authed()
        H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
        self.assertEqual(self.c.req("POST", "/api/v1/cycles", "{}", H)[0], 400)  # no Idempotency-Key
        H["Idempotency-Key"] = "k1"
        s, b, _ = self.c.req("POST", "/api/v1/cycles", "{}", H)
        self.assertEqual(s, 200); self.assertTrue(json.loads(b)["dry_run"])
        n = self.ctx.db.conn().execute("SELECT COUNT(*) FROM cycle").fetchone()[0]
        self.assertEqual(n, 0)  # dry-run wrote no cycle
        H["Idempotency-Key"] = "k2"
        s, b1, _ = self.c.req("POST", "/api/v1/cycles", json.dumps({"dry_run": False}), H)
        s2, b2, h2 = self.c.req("POST", "/api/v1/cycles", json.dumps({"dry_run": False}), H)
        self.assertEqual(b1, b2); self.assertEqual(h2.get("Idempotent-Replay"), "true")
        self.assertEqual(self.ctx.db.conn().execute("SELECT COUNT(*) FROM cycle").fetchone()[0], 1)

    def test_approve_via_dashboard_form_and_html_escaping(self):
        stub_all(self.ctx)
        scheduler.trigger_cycle(self.ctx)
        with self.ctx.db.tx() as c:
            tid = c.execute("SELECT id FROM task LIMIT 1").fetchone()[0]
        aid = self.ctx.approvals.request(tid, "deploy<script>alert(1)</script>", "mock://x", "d", "a" * 64)
        csrf = self.authed()
        s, page, h = self.c.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn("MOCK MODE", page); self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;", page); self.assertIn("NOT publicly deployed", page)
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        # form post without csrf rejected, with csrf accepted
        self.assertEqual(self.c.req("POST", "/approvals/%s/approve" % aid, "", {"Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        s, _, _ = self.c.req("POST", "/approvals/%s/approve" % aid, "csrf=" + csrf, {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(s, 302)
        st = self.ctx.db.conn().execute("SELECT status FROM approval WHERE id=?", (aid,)).fetchone()[0]
        self.assertEqual(st, "APPROVED")

    def test_pagination_cap_and_config_hides_workspace(self):
        self.authed()
        s, b, _ = self.c.req("GET", "/api/v1/audit?limit=100000")
        self.assertEqual(s, 200); self.assertLessEqual(len(json.loads(b)), 100)
        cfg = self.c.req("GET", "/api/v1/config")[1]
        self.assertNotIn(self.ctx.root, cfg)

    def test_mutations_blocked_in_design_only(self):
        csrf = self.authed()
        self.ctx.cfg = Config(mode="DESIGN_ONLY", workspace_root=self.ctx.root)
        self.ctx.policy.cfg = self.ctx.cfg
        s, _, _ = self.c.req("POST", "/api/v1/pause", "", {"X-CSRF-Token": csrf})
        self.assertEqual(s, 403)


class QuotaBackupRestart(Base):
    def test_S11_quota_fails_closed(self):
        ctx = make(self.tmp)
        with self.assertRaises(PolicyDenied): ctx.quota.reserve("unknown-provider")
        ctx.quota.report("p", 2)
        ctx.quota.reserve("p"); ctx.quota.reserve("p")
        with self.assertRaises(PolicyDenied): ctx.quota.reserve("p")  # exhausted
        ctx.quota.report("q", 5)
        ctx.clock.advance(25 * 3600)
        with self.assertRaises(PolicyDenied): ctx.quota.reserve("q")  # stale
        ctx.quota.report("q", 5)
        ctx.quota.reserve("q")

    def test_backup_restore_roundtrip_never_overwrites(self):
        ctx = make(self.tmp)
        stub_all(ctx)
        scheduler.trigger_cycle(ctx); ctx.engine.run_until_idle()
        before = ctx.db.conn().execute("SELECT COUNT(*) FROM task").fetchone()[0]
        path = backup.backup(ctx)
        with ctx.db.tx() as c:
            c.execute("DELETE FROM task")  # damage the live DB
        target = os.path.join(self.tmp, "restored.db")
        res = backup.restore_check(path, target)
        self.assertTrue(res["integrity_ok"]); self.assertEqual(res["counts"]["task"], before)
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM task").fetchone()[0], 0)  # live untouched
        with self.assertRaises(FileExistsError): backup.restore_check(path, target)
        self.assertIn("NOT encrypted", res["note"])

    def test_restart_resumes_unfinished_cycle(self):
        ctx = make(self.tmp)
        stub_all(ctx)
        scheduler.trigger_cycle(ctx)
        for _ in range(3):
            ctx.engine.step()
        done = ctx.db.conn().execute("SELECT COUNT(*) FROM task WHERE status='SUCCEEDED'").fetchone()[0]
        self.assertEqual(done, 3)
        del ctx  # simulated crash/restart: new process, same workspace
        cfg = Config(mode="LOCAL_MOCK", environment_attested=True, workspace_root=os.path.join(self.tmp, "ws")).validate()
        ctx2 = Context(cfg, clock=FakeClock(scheduler.ANCHOR + 10 * 48 * 3600 + 4 * 3600))
        stub_all(ctx2)
        ctx2.engine.run_until_idle()
        rows = [r[0] for r in ctx2.db.conn().execute("SELECT status FROM task")]
        self.assertTrue(all(r == "SUCCEEDED" for r in rows), rows)
        self.assertEqual(ctx2.db.conn().execute("SELECT COUNT(*) FROM cycle").fetchone()[0], 1)

    def test_restart_reclaims_expired_lease(self):
        ctx = make(self.tmp)
        stub_all(ctx)
        scheduler.trigger_cycle(ctx)
        t = ctx.engine.claim("dead-worker")
        self.assertIsNotNone(t)  # worker 'dies' holding a lease
        ctx.clock.advance(301)
        ctx.engine.run_until_idle()
        rows = [r[0] for r in ctx.db.conn().execute("SELECT status FROM task")]
        self.assertTrue(all(r == "SUCCEEDED" for r in rows), rows)


if __name__ == "__main__":
    unittest.main()
