import json
import os
import unittest

from factory import research, scheduler
from factory.errors import PolicyDenied
from factory.handlers import _hints
from tests.test_factory import Base, make, stub_all


def run_to(ctx, n):
    scheduler.trigger_cycle(ctx)
    for _ in range(n):
        ctx.engine.step()


class Research2(Base):
    def test_R01_fixture_has_20_items_and_two_prohibited_sources_rejected(self):
        ctx = make(self.tmp); run_to(ctx, 1)
        r = json.loads(ctx.db.conn().execute("SELECT result FROM task WHERE name='research'").fetchone()[0])
        self.assertEqual((r["accepted"] + len(r["rejected"]), [x["id"] for x in r["rejected"]]), (20, ["p06", "p13"]))

    def test_R02_near_duplicates_and_same_group_collapse(self):
        ctx = make(self.tmp); run_to(ctx, 2)
        ev = ctx.read_json({"cycle_id": 1}, "verify_evidence", "evidence_verified.json")
        by = {d["id"]: d for d in ev["duplicates"]}
        self.assertEqual(sorted(by), ["p02", "p07", "p12", "p14", "p19", "p20"])
        self.assertIn("near-duplicate", by["p02"]["reason"]); self.assertIn("independence group", by["p07"]["reason"])
        self.assertEqual({k: len(v["independent"]) for k, v in ev["clusters"].items()}, {"expenses": 4, "invoices": 4, "medicine": 4})
        self.assertEqual(ev["unassigned"], [])

    def test_R02_jaccard_threshold_boundaries(self):
        a, b = research.tokens("alpha beta gamma delta epsilon"), research.tokens("alpha beta gamma delta zeta")
        self.assertAlmostEqual(research.jaccard(a, b), 4 / 6)
        self.assertEqual(research.jaccard(set(), set()), 0.0)
        kept, dups = research.dedupe_evidence([
            {"id": "x", "independence_group": "1", "pain": "alpha beta gamma delta epsilon"},
            {"id": "y", "independence_group": "2", "pain": "alpha beta gamma delta zeta"},       # 0.67 -> dup
            {"id": "z", "independence_group": "3", "pain": "alpha beta unrelated words entirely"}])  # < 0.6 -> kept
        self.assertEqual(([k["id"] for k in kept], [d["id"] for d in dups]), (["x", "z"], ["y"]))

    def test_R03_cluster_scores_are_exact_and_evidence_derived(self):
        ctx = make(self.tmp); run_to(ctx, 3)
        sc = ctx.read_json({"cycle_id": 1}, "score", "score.json")
        self.assertEqual({k: v["score"] for k, v in sc["clusters"].items()}, {"expenses": 83, "invoices": 80, "medicine": 82})
        self.assertEqual(sc["clusters"]["expenses"]["components"]["pain"], 3)   # mean strength 3.25 -> 3, derived not hinted

    def test_R04_gate_beats_rank_single_source_type_fails(self):
        ctx = make(self.tmp); run_to(ctx, 4)
        d = ctx.read_json({"cycle_id": 1}, "decision", "decision.json")
        med = next(x for x in d["shortlist"] if x["cluster"] == "medicine")
        self.assertEqual(med["outcome"], "VALIDATE"); self.assertIn("fewer than 2 source types", med["gate_failures"])
        self.assertGreater(med["score"], 75)   # high score alone is not enough
        self.assertEqual(d["selected"]["slug"], "pocket-expenses")
        self.assertEqual(len(d["shortlist"]), 3)
        self.assertEqual({r["slug"] for r in d["rejected_alternatives"]}, {"invoice-checklist", "pill-tracker"})

    def test_R04_unknown_recurrence_gives_unknown_score(self):
        self.assertEqual(research.derive([{"strength": 4, "recurrence": "unknown"}])["repeat_use"], None)
        self.assertEqual(research.derive([])["pain"], None)

    def test_R05_demand_estimate_never_invents_numbers(self):
        e = research.demand_estimate({})
        self.assertTrue(all(e[k] is None for k in ("search_proxy", "serviceable_market", "reachable_users", "adoption_rate", "expected_conversion", "trend")))
        self.assertEqual(e["confidence"], "NONE")
        e = research.demand_estimate({"search_proxy": {"value": 1000}, "adoption_rate": {"value": 0.02, "basis": "founder assumption"}, "trend_index": 60})
        self.assertIsNone(e["search_proxy"])                 # number without a basis is refused
        self.assertEqual(e["adoption_rate"]["basis"], "founder assumption")
        self.assertEqual(e["trend"]["label"], "RELATIVE_INDEX_NOT_SEARCH_VOLUME")
        self.assertEqual(e["confidence"], "LOW")

    def test_R06_founder_idea_intake_validation_and_duplicates(self):
        ctx = make(self.tmp); cl = _hints(ctx)
        self.assertEqual(research.intake_idea(ctx, {"title": "x"})["status"], "REJECTED")
        a = research.intake_idea(ctx, {"title": "Tablet log", "pain": "Parents forget daily tablets", "audience": "caregivers"}, cl)
        self.assertEqual(a["status"], "NEW")
        b = research.intake_idea(ctx, {"title": "Tablet log", "pain": "Parents forget daily tablets!", "audience": "caregivers"}, cl)
        self.assertEqual((b["status"], b["of_idea"]), ("DUPLICATE", a["id"]))
        self.assertEqual(ctx.db.conn().execute("SELECT COUNT(*) FROM idea").fetchone()[0], 1)

    def test_R08_founder_idea_cannot_skip_the_evidence_gate(self):
        ctx = make(self.tmp)
        research.intake_idea(ctx, {"title": "Crypto bot", "pain": "I want to trade automatically", "audience": "me"})
        run_to(ctx, 4)
        d = ctx.read_json({"cycle_id": 1}, "decision", "decision.json")
        self.assertNotIn("crypto", json.dumps(d).lower())     # ideas are not candidates until backed by evidence
        self.assertEqual(ctx.db.conn().execute("SELECT status FROM idea").fetchone()[0], "NEW")

    def test_R08_intake_blocked_when_killed(self):
        ctx = make(self.tmp); ctx.db.set_control("kill", "1")
        with self.assertRaises(PolicyDenied): research.intake_idea(ctx, {"title": "t", "pain": "p", "audience": "a"})

    def test_R09_all_candidates_built_or_failing_means_validate_not_rebuild(self):
        ctx = make(self.tmp)
        with ctx.db.tx() as c:
            for slug in ("pocket-expenses", "invoice-checklist"):
                c.execute("INSERT INTO product VALUES (?,?,?,?,?,?,?)", (slug, slug, slug, "BUILT_MOCK", "p." + slug, "0.1.0-mock", 0))
        run_to(ctx, 4)
        d = ctx.read_json({"cycle_id": 1}, "decision", "decision.json")
        self.assertEqual((d["outcome"], d["selected"]), ("VALIDATE", None))
        self.assertEqual(ctx.db.conn().execute("SELECT status FROM task WHERE name='prd'").fetchone()[0], "PENDING")
        ctx.engine.step()   # prd refuses to build
        self.assertEqual(ctx.db.conn().execute("SELECT status FROM task WHERE name='prd'").fetchone()[0], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
