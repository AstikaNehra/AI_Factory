import json
import os
import unittest

from factory import gen, scheduler
from factory.errors import PolicyDenied
from tests.test_factory import Base, HAVE_OSA, make


def pend(ctx):
    return [dict(r) for r in ctx.db.conn().execute("SELECT * FROM approval WHERE status='PENDING' ORDER BY created_at")]


def task(ctx, name):
    return dict(ctx.db.conn().execute("SELECT * FROM task WHERE name=?", (name,)).fetchone())


class VideoUnit(Base):
    GOOD = {"ok": True, "duration": 24.0, "width": 1080, "height": 1920, "fps": 30.0, "audio_tracks": 0, "bytes": 1_700_000,
            "samples": 12, "non_blank_samples": 12, "distinct_frames": 8}
    SC = [("", "Log a cash spend", 4), ("", "Totals update", 5), ("", "By category", 5), ("", "Export CSV", 5), ("", "Offline", 5)]

    def test_MED03_good_video_passes_and_each_defect_is_caught(self):
        self.assertEqual(gen.validate_video(self.GOOD, self.SC), [])
        bad = lambda **k: gen.validate_video(dict(self.GOOD, **k), self.SC)
        self.assertTrue(bad(duration=12.0)); self.assertTrue(bad(duration=40.0)); self.assertTrue(bad(width=720))
        self.assertTrue(bad(audio_tracks=1)); self.assertTrue(bad(non_blank_samples=11)); self.assertTrue(bad(distinct_frames=1))
        self.assertTrue(bad(fps=24.0)); self.assertTrue(bad(bytes=30_000_000)); self.assertTrue(bad(duration=30.0))  # timeline mismatch
        self.assertTrue(gen.validate_video({"ok": False}, self.SC))

    def test_MED03_caption_rules(self):
        self.assertTrue(gen.validate_video(self.GOOD, self.SC[:4] + [("", "x" * 80, 5)]))
        self.assertTrue(gen.validate_video(self.GOOD, self.SC[:4] + [("", "Guaranteed savings", 5)]))
        srt, vtt = gen.captions(self.SC)
        self.assertIn("00:00:04,000 --> 00:00:09,000", srt); self.assertTrue(vtt.startswith("WEBVTT"))

    def test_MED04_store_listing_limits_and_claims(self):
        ok = gen.store_pack("pocket-expenses")["listing.json"]
        self.assertEqual(gen.check_listing(ok), [])
        self.assertTrue(gen.check_listing(dict(ok, title="T" * 31)))
        self.assertTrue(gen.check_listing(dict(ok, short_description="s" * 81)))
        self.assertTrue(gen.check_listing(dict(ok, full_description="The #1 app, guaranteed")))
        self.assertTrue(gen.check_listing(dict(ok, title="Google Expenses")))
        ds = gen.store_pack("invoice-checklist")["data_safety_draft.json"]
        self.assertEqual(ds["label"], "DRAFT_FOUNDER_MUST_VERIFY")

    def test_MED07_post_validation(self):
        self.assertEqual(gen.check_post(gen.post_text("pocket-expenses", "x_mock"), 280), [])
        self.assertTrue(gen.check_post("see https://example.com", 280)); self.assertTrue(gen.check_post("x" * 300, 280))
        self.assertTrue(gen.check_post("best in class, guaranteed", 280))
        self.assertIn("AI-assisted", gen.post_text("pocket-expenses", "x_mock"))   # disclosure present


class PlayAndSocial(Base):
    def test_MED02_store_state_machine_forbids_skipping_review(self):
        ctx = make(self.tmp); pl = ctx.play
        with self.assertRaises(PolicyDenied): pl.transition("p1", "1", "UPLOADED")        # must start at DRAFT
        pl.transition("p1", "1", "DRAFT"); pl.transition("p1", "1", "UPLOADED"); pl.transition("p1", "1", "SUBMITTED")
        with self.assertRaises(PolicyDenied): pl.transition("p1", "1", "LIVE")            # SUBMITTED is not LIVE
        pl.transition("p1", "1", "IN_REVIEW"); pl.transition("p1", "1", "REJECTED")
        with self.assertRaises(PolicyDenied): pl.transition("p1", "1", "LIVE")            # rejected cannot go live
        pl.transition("p1", "1", "DRAFT")
        self.assertEqual(pl.state("p1", "1"), "DRAFT")

    def test_MED07_duplicate_post_suppressed_and_cancel_rules(self):
        ctx = make(self.tmp); now = ctx.clock.now(); due = str(now + 3600)
        a = ctx.social.schedule("p", "x_mock", "dig1", due, "k1", now)
        b = ctx.social.schedule("p", "x_mock", "dig1", due, "k2", now)      # same content, same channel
        self.assertTrue(b["duplicate_suppressed"]); self.assertEqual(a["provider_id"], b["provider_id"])
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM social_post").fetchone()[0], 1)
        c = ctx.social.schedule("p", "shorts_mock", "dig1", due, "k3", now)  # different channel is allowed
        self.assertFalse(c["duplicate_suppressed"])
        self.assertTrue(ctx.social.cancel(a["provider_id"], now))
        with self.assertRaises(PolicyDenied): ctx.social.cancel(a["provider_id"], now)         # already cancelled
        late = ctx.social.schedule("p", "x_mock", "dig2", str(now - 1), "k4", now)
        with self.assertRaises(PolicyDenied): ctx.social.cancel(late["provider_id"], now)       # already due


@unittest.skipUnless(HAVE_OSA and os.path.exists("/usr/bin/swiftc"), "osascript/swiftc unavailable")
class FullFlow(Base):
    def setUp(self):
        super().setUp()
        self.ctx = make(self.tmp)
        scheduler.trigger_cycle(self.ctx); self.ctx.engine.run_until_idle()

    def founder_approves_next(self, expect_target):
        p = [x for x in pend(self.ctx) if x["target"] == expect_target]; self.assertEqual(len(p), 1, pend(self.ctx))
        self.ctx.approvals.decide(p[0]["id"], True, "founder")   # the TEST plays founder; approvals are per target
        self.ctx.engine.run_until_idle()

    def test_MED01_video_rendered_and_validated_for_real(self):
        vr = json.load(open(os.path.join(self.ctx.root, "artifacts/cycle-10/video/video_report.json")))
        pr = vr["probe"]
        self.assertEqual((pr["width"], pr["height"], pr["audio_tracks"]), (1080, 1920, 0))
        self.assertTrue(20 <= pr["duration"] <= 35); self.assertEqual(vr["problems"], [])
        self.assertEqual(pr["non_blank_samples"], pr["samples"]); self.assertGreaterEqual(pr["distinct_frames"], 3)
        self.assertFalse(vr["published"])
        rights = json.load(open(os.path.join(self.ctx.root, "products", [d for d in os.listdir(os.path.join(self.ctx.root, "products"))][0], "marketing/../../..", "artifacts/cycle-10/video/video_rights.json")))
        self.assertEqual((rights["music"], rights["stock_footage"]), ("none", "none"))

    def test_MED01_full_flow_requires_three_separate_approvals_and_one_manual_step(self):
        c = self.ctx
        self.assertEqual(task(c, "social_draft")["status"], "SUCCEEDED")                 # drafting is free, sending is gated
        self.assertEqual(task(c, "social_mock")["status"], "PENDING")
        self.founder_approves_next("mock-hosting/pocket-expenses")
        self.assertEqual(task(c, "verify_deploy")["status"], "SUCCEEDED")
        pm = task(c, "play_mock"); self.assertEqual(pm["status"], "WAITING_MANUAL_SETUP")
        self.assertEqual((pm["attempts"], c.play.state("x", "y")), (1, None))
        self.assertEqual(c.db.conn().execute("SELECT COUNT(*) FROM release WHERE channel='play'").fetchone()[0], 0)  # nothing uploaded yet
        c.engine.run_until_idle(); self.assertEqual(task(c, "play_mock")["status"], "WAITING_MANUAL_SETUP")   # stays parked
        c.engine.mark_manual_done(pm["id"]); c.engine.run_until_idle()
        self.assertEqual(task(c, "play_mock")["status"], "WAITING_APPROVAL")
        self.founder_approves_next("mock-play/pocket-expenses")
        self.assertEqual(task(c, "play_mock")["status"], "SUCCEEDED")
        self.assertEqual(c.db.conn().execute("SELECT state FROM release WHERE channel='play'").fetchone()[0], "SUBMITTED")  # not LIVE
        self.assertEqual(c.db.conn().execute("SELECT COUNT(*) FROM social_post").fetchone()[0], 0)       # deploy approval did not release social
        self.assertEqual(task(c, "social_mock")["status"], "WAITING_APPROVAL")
        self.assertEqual({x["target"] for x in pend(c)}, {"mock-social/pocket-expenses"})
        self.founder_approves_next("mock-social/pocket-expenses")
        self.assertEqual(c.db.conn().execute("SELECT status FROM cycle").fetchone()[0], "COMPLETE")
        rows = [dict(r) for r in c.db.conn().execute("SELECT channel,status,mock FROM social_post ORDER BY channel")]
        self.assertEqual(rows, [{"channel": "shorts_mock", "status": "SCHEDULED", "mock": 1}, {"channel": "x_mock", "status": "SCHEDULED", "mock": 1}])
        self.assertEqual(c.db.conn().execute("SELECT state FROM product").fetchone()[0], "DEPLOYED_MOCK_VERIFIED")
        self.assertEqual(c.db.conn().execute("SELECT COUNT(*) FROM approval WHERE status='CONSUMED'").fetchone()[0], 3)

    def test_MED05_manual_done_only_valid_for_waiting_task(self):
        with self.assertRaises(PolicyDenied): self.ctx.engine.mark_manual_done(task(self.ctx, "qa")["id"])

    def test_MED06_missing_scope_channel_gets_manual_pack_not_a_post(self):
        posts = self.ctx.read_json({"cycle_id": 1}, "social_draft", "posts.json")
        self.assertEqual([p["channel"] for p in posts["posts"]], ["shorts_mock", "x_mock"])
        self.assertEqual([m["channel"] for m in posts["manual"]], ["photo_mock"])
        self.assertEqual(posts["manual"][0]["missing_scopes"], ["publish"])
        self.assertTrue(os.path.exists(os.path.join(self.ctx.root, "artifacts/cycle-10/social_draft/manual_post_photo_mock.md")))

    def test_MED07_approved_social_content_change_invalidates_approval(self):
        c = self.ctx
        self.founder_approves_next("mock-hosting/pocket-expenses")
        c.engine.mark_manual_done(task(c, "play_mock")["id"]); c.engine.run_until_idle()
        self.founder_approves_next("mock-play/pocket-expenses")
        p = [x for x in pend(c) if x["target"] == "mock-social/pocket-expenses"][0]; c.approvals.decide(p["id"], True, "founder")
        # tamper with the draft after approval: the stored artifact hash check must stop the send
        path = os.path.join(c.root, "artifacts/cycle-10/social_draft/posts.json")
        with open(path, "a") as f: f.write(" ")
        c.engine.run_until_idle()
        t = task(c, "social_mock"); self.assertEqual(t["status"], "BLOCKED"); self.assertIn("hash mismatch", t["error_code"])
        self.assertEqual(c.db.conn().execute("SELECT COUNT(*) FROM social_post").fetchone()[0], 0)

    def test_MED08_store_pack_contents_and_honesty_labels(self):
        sp = json.load(open(os.path.join(self.ctx.root, "artifacts/cycle-10/store_pack/store_pack_manifest.json")))
        self.assertFalse(sp["package_id_registered"]); self.assertIn("NOT_GENERATED", sp["screenshots"]); self.assertTrue(sp["video_ok"])
        ds = json.load(open(os.path.join(self.ctx.root, "artifacts/cycle-10/store_pack/data_safety_draft.json")))
        self.assertEqual(ds["label"], "DRAFT_FOUNDER_MUST_VERIFY")
        chk = open(os.path.join(self.ctx.root, "artifacts/cycle-10/store_pack/founder_checklist.md")).read()
        self.assertIn("first manual upload", chk); self.assertIn("never creates accounts", chk)

    def test_MED09_rollback_plan_has_owner_triggers_and_admits_not_automated(self):
        rb = open(os.path.join(self.ctx.root, "artifacts/cycle-10/store_pack/rollback_plan.md")).read()
        for needle in ("Owner: founder", "Triggers", "fresh founder approval", "Not built: automated rollback execution"):
            self.assertIn(needle, rb)

    def test_MED10_verify_deploy_catches_provider_mismatch(self):
        c = self.ctx
        p = pend(c)[0]; c.approvals.decide(p["id"], True, "founder")
        with c.db.tx() as cx:   # make the provider's own record disagree with the receipt the factory holds
            pass
        # run only until deploy_mock finishes, then corrupt the provider record before verification
        t = c.engine.claim("w"); self.assertEqual(t["name"], "deploy_mock"); c.engine.execute(t)
        with c.db.tx() as cx:
            cx.execute("UPDATE mock_provider_deploy SET receipt=replace(receipt,'mock-','evil-')")
        c.engine.run_until_idle()
        v = task(c, "verify_deploy"); self.assertEqual(v["status"], "FAILED"); self.assertIn("VERIFY_FAILED", v["error_code"])
        self.assertEqual(task(c, "play_mock")["status"], "PENDING")            # downstream does not proceed
        self.assertEqual(c.db.conn().execute("SELECT status FROM cycle").fetchone()[0], "BLOCKED")

    def test_quota_counts_outbound_sends(self):
        c = self.ctx
        self.founder_approves_next("mock-hosting/pocket-expenses")
        used = {r["provider"]: r["used"] for r in c.quota.snapshot()}
        self.assertEqual((used["mock-hosting"], used["mock-play"], used["mock-social"]), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
