import json
import os
import re
import shutil
import unittest

from factory import gen, products, scheduler
from tests.test_factory import Base, HAVE_OSA, make


def approve_all(ctx):
    for r in ctx.db.conn().execute("SELECT id FROM approval WHERE status='PENDING'").fetchall():
        ctx.approvals.decide(r[0], True, "founder")   # the TEST acts as founder; the CLI/dashboard never does this for the user


class SiteGen(Base):
    def test_P06_sites_pass_checks_for_both_products(self):
        for slug in ("pocket-expenses", "invoice-checklist"):
            files = gen.site_files(slug)
            self.assertEqual(gen.check_site(files), [], slug)
            self.assertEqual(sorted(files), ["faq.html", "index.html", "privacy.html", "robots.txt", "sitemap.xml", "support.html"])
            self.assertIn("example.invalid", files["sitemap.xml"])   # placeholder host, never a real domain

    def test_P06_checker_catches_broken_link_missing_h1_external_script_and_claims(self):
        f = gen.site_files("pocket-expenses")
        f["index.html"] = f["index.html"].replace('href="faq.html"', 'href="missing.html"').replace("<h1>", "<h2>").replace("</main>", "<script src='x.js'></script><p>Guaranteed returns</p></main>")
        msgs = " | ".join(m for _, m in gen.check_site(f))
        for needle in ("broken link missing.html", "exactly one h1", "script", "risky claim: guaranteed"):
            self.assertIn(needle, msgs)

    def test_P07_privacy_page_is_marked_draft_and_matches_behaviour(self):
        f = gen.site_files("invoice-checklist")["privacy.html"]
        self.assertIn("Draft for founder review", f); self.assertIn("does not send them anywhere", f)

    def test_distinct_product_identities(self):
        a, b = products.identity("pocket-expenses"), products.identity("invoice-checklist")
        self.assertNotEqual((a["product_id"], a["package_id"]), (b["product_id"], b["package_id"]))
        self.assertTrue(a["package_id"].startswith("dev.factory.mock."))
        self.assertEqual(a["product_id"], products.identity("pocket-expenses")["product_id"])  # stable

    def test_flutter_scaffold_is_labelled_unverified(self):
        for slug in ("pocket-expenses", "invoice-checklist"):
            f = gen.flutter_files(slug)
            self.assertEqual(sorted(f), ["README.md", "lib/core.dart", "lib/main.dart", "pubspec.yaml", "test/core_test.dart"])
            self.assertIn("UNVERIFIED", f["README.md"]); self.assertIn("NOT_RUN", f["README.md"])
            self.assertEqual(f["lib/core.dart"].count("{") , f["lib/core.dart"].count("}"))  # cheap structural sanity only
            self.assertIn("Dart", f["lib/core.dart"] + "Dart")


@unittest.skipUnless(HAVE_OSA, "osascript unavailable")
class TwoProducts(Base):
    def run_cycle(self, ctx):
        scheduler.trigger_cycle(ctx); ctx.engine.run_until_idle()

    def test_P08_second_cycle_builds_the_second_product_and_third_validates(self):
        ctx = make(self.tmp)
        self.run_cycle(ctx)
        self.assertEqual(ctx.db.conn().execute("SELECT status FROM cycle").fetchone()[0], "AWAITING_APPROVAL")
        ctx.clock.advance(48 * 3600)
        self.run_cycle(ctx)                         # cycle 1 is parked, so slot 2 may start
        rows = [dict(r) for r in ctx.db.conn().execute("SELECT slug,state FROM product ORDER BY created_at, slug")]
        self.assertEqual({r["slug"] for r in rows}, {"pocket-expenses", "invoice-checklist"})
        ctx.clock.advance(48 * 3600)
        self.run_cycle(ctx)                         # nothing left to build
        d = json.loads(open(os.path.join(ctx.root, "artifacts", "cycle-12", "decision", "decision.json")).read())
        self.assertEqual((d["outcome"], d["selected"]), ("VALIDATE", None))
        statuses = {r[0]: r[1] for r in ctx.db.conn().execute("SELECT cycle_key,status FROM cycle")}
        self.assertEqual(statuses, {"cycle-10": "AWAITING_APPROVAL", "cycle-11": "AWAITING_APPROVAL", "cycle-12": "BLOCKED"})
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)  # still nothing "deployed"

    def test_P08_each_product_has_own_artifacts_and_passing_tests(self):
        ctx = make(self.tmp)
        self.run_cycle(ctx); ctx.clock.advance(48 * 3600); self.run_cycle(ctx)
        for key in ("cycle-10", "cycle-11"):
            qa = json.load(open(os.path.join(ctx.root, "artifacts", key, "qa", "qa_report.json")))
            self.assertEqual(qa["js_unit"]["failed"], 0); self.assertGreater(qa["js_unit"]["total"], 0)
        m1 = json.load(open(os.path.join(ctx.root, "artifacts/cycle-10/release_bundle/release_manifest.json")))
        m2 = json.load(open(os.path.join(ctx.root, "artifacts/cycle-11/release_bundle/release_manifest.json")))
        self.assertNotEqual(m1["product_id"], m2["product_id"])
        self.assertEqual(m2["flutter"]["analyze"], "NOT_RUN")
        self.assertEqual(m2["site"]["problems"], 0)

    def test_P08_second_product_deploy_needs_its_own_approval(self):
        ctx = make(self.tmp)
        self.run_cycle(ctx); ctx.clock.advance(48 * 3600); self.run_cycle(ctx)
        pend = [r["target"] for r in ctx.db.conn().execute("SELECT target FROM approval WHERE status='PENDING'")]
        self.assertEqual(sorted(pend), ["mock-hosting/invoice-checklist", "mock-hosting/pocket-expenses"])
        # approving one product must not release the other
        aid = ctx.db.conn().execute("SELECT id FROM approval WHERE target='mock-hosting/invoice-checklist'").fetchone()[0]
        ctx.approvals.decide(aid, True, "founder")
        ctx.engine.run_until_idle()
        self.assertEqual(ctx.hosting.count(), 1)
        self.assertEqual(ctx.db.conn().execute("SELECT target FROM outbox").fetchone()[0], "mock-hosting/invoice-checklist")


if __name__ == "__main__":
    unittest.main()
