"""Role handlers. Deterministic code; the only 'model' is the labeled MOCK provider."""
import json
import os
import re
import shutil
import sys

from . import gen, outbox, products, research, scoring
from .context import sha256
from .errors import ManualSetupRequired, PolicyDenied, WaitingApproval
from .runner import run_fixed, run_video



def _load(path):
    with open(path) as f:
        return json.load(f)


class SourceRegistry:
    def __init__(self, path):
        self.data = {k: v for k, v in _load(path).items() if not k.startswith("_")}

    def check(self, source_id):
        s = self.data.get(source_id)
        if s is None:
            return False, "source not in registry (deny by default)"
        if s["status"] != "allowed":
            return False, "source disabled: " + s["permission_basis"]
        return True, "ok"


def dedupe(items):
    seen, kept, dups = set(), [], []
    for e in items:
        (dups if e["independence_group"] in seen else kept).append(e)
        seen.add(e["independence_group"])
    return kept, dups


def decide(components, feasibility, kept, segment, benefit, synthetic_all):
    score, missing = scoring.weighted(components)
    ok, reasons = scoring.gate(score, feasibility, len(kept), len({e["source_type"] for e in kept}), segment, benefit)
    outcome = "BUILD_NEW" if ok else "VALIDATE"
    return {"outcome": outcome, "score": score, "missing": missing, "gate_failures": reasons,
            "demo_only": bool(synthetic_all), "weights_version": scoring.WEIGHTS_VERSION}


def _hints(ctx):
    d = _load(os.path.join(ctx.fixtures_dir, "cluster_hints.json"))
    d.pop("_note", None)
    return d


def h_research(ctx, t):
    reg = SourceRegistry(os.path.join(ctx.fixtures_dir, "sources.json"))
    accepted, rejected = [], []
    for e in _load(os.path.join(ctx.fixtures_dir, "pains.json")):
        ok, why = reg.check(e["source_id"])
        (accepted if ok else rejected).append(e if ok else {"id": e["id"], "source_id": e["source_id"], "reason": why})
    p = ctx.write_json(t, "evidence_accepted.json", {"label": "SYNTHETIC", "items": accepted, "rejected": rejected})
    return {"ok": True, "artifacts": [p], "accepted": len(accepted), "rejected": rejected}


def h_verify_evidence(ctx, t):
    data = ctx.read_json(t, "research", "evidence_accepted.json")
    kept, dups = research.dedupe_evidence(data["items"])
    groups, unassigned = research.cluster(kept, _hints(ctx))
    clusters = {}
    for cid, items in groups.items():
        clusters[cid] = {"independent": items, "source_types": sorted({e["source_type"] for e in items}),
                         "derived": research.derive(items)}
    out = {"label": "SYNTHETIC", "clusters": clusters, "duplicates": dups, "unassigned": [e["id"] for e in unassigned],
           "synthetic_all": all(e.get("synthetic") for e in kept), "near_dup_threshold": research.NEAR_DUP}
    return {"ok": True, "artifacts": [ctx.write_json(t, "evidence_verified.json", out)],
            "independent": {k: len(v["independent"]) for k, v in clusters.items()}, "duplicates": [d["id"] for d in dups]}


def h_score(ctx, t):
    ev = ctx.read_json(t, "verify_evidence", "evidence_verified.json")
    hints = _hints(ctx)
    out = {"label": "MOCK_MODEL_OUTPUT_SYNTHETIC", "weights_version": scoring.WEIGHTS_VERSION, "clusters": {}}
    for cid, cl in ev["clusters"].items():
        h = dict(hints[cid]["hints"]); h.update(cl["derived"])
        comps = ctx.model.generate_structured(scoring.SCHEMA, {"hints": h})
        score, missing = scoring.weighted(comps)
        out["clusters"][cid] = {"components": comps, "score": score, "missing": missing, "feasibility": hints[cid]["feasibility"],
                                "segment": hints[cid]["segment"], "measurable_benefit": hints[cid]["measurable_benefit"]}
    return {"ok": True, "artifacts": [ctx.write_json(t, "score.json", out)],
            "scores": {k: v["score"] for k, v in out["clusters"].items()}}


def h_decision(ctx, t):
    ev = ctx.read_json(t, "verify_evidence", "evidence_verified.json")
    sc = ctx.read_json(t, "score", "score.json")
    hints = _hints(ctx)
    built = {r[0] for r in ctx.db.conn().execute("SELECT slug FROM product")}
    cands = []
    for cid, s in sc["clusters"].items():
        cl = ev["clusters"][cid]
        d = decide(s["components"], s["feasibility"], cl["independent"], s["segment"], s["measurable_benefit"], ev["synthetic_all"])
        slug = hints[cid]["slug"]
        d.update(cluster=cid, slug=slug, label=hints[cid]["label"], independent=len(cl["independent"]),
                 source_types=cl["source_types"], already_built=slug in built, buildable=products.CATALOG[slug]["src"] is not None)
        cands.append(d)
    cands.sort(key=lambda d: (-(d["score"] if d["score"] is not None else -1), d["cluster"]))
    shortlist = cands[:3]
    chosen = next((d for d in cands if d["outcome"] == "BUILD_NEW" and not d["already_built"] and d["buildable"]), None)
    rejected = []
    for d in cands:
        if d is chosen:
            continue
        why = ("gate failed: " + "; ".join(d["gate_failures"])) if d["outcome"] != "BUILD_NEW" else \
              ("already built (portfolio)" if d["already_built"] else ("no reviewed source available to build" if not d["buildable"] else "lower rank than the chosen candidate"))
        rejected.append({"cluster": d["cluster"], "slug": d["slug"], "score": d["score"], "why_rejected": why})
    if chosen:
        ident = products.identity(chosen["slug"])
        out = {"outcome": "BUILD_NEW", "selected": ident, "cluster": chosen["cluster"], "score": chosen["score"], "demo_only": chosen["demo_only"]}
    else:
        out = {"outcome": "VALIDATE", "selected": None, "cluster": None, "score": None, "demo_only": True,
               "note": "no candidate passed the gate and is unbuilt: collect more independent evidence"}
    out.update(shortlist=[{k: d[k] for k in ("cluster", "slug", "score", "outcome", "gate_failures", "independent", "source_types", "already_built")} for d in shortlist],
               rejected_alternatives=rejected, weights_version=scoring.WEIGHTS_VERSION)
    memo = ("# Decision memo (MOCK)\n\nOutcome: **%s**\nSelected: %s (score %s)\n\n## Shortlist\n%s\n\n## Rejected alternatives\n%s\n\n"
            "> Evidence is SYNTHETIC. Demand is NOT validated. This build only proves the pipeline.\n"
            % (out["outcome"], out["selected"]["slug"] if out["selected"] else "none", out["score"],
               "\n".join("- %s score=%s %s %s" % (d["slug"], d["score"], d["outcome"], d["gate_failures"] or "") for d in shortlist),
               "\n".join("- %s: %s" % (r["slug"], r["why_rejected"]) for r in rejected) or "- none"))
    p1 = ctx.write_json(t, "decision.json", out)
    p2 = ctx.write_file(t, ctx.task_rel(t, "decision_memo.md"), memo.encode())
    return {"ok": True, "artifacts": [p1, p2], "outcome": out["outcome"], "score": out["score"], "selected": out["selected"] and out["selected"]["slug"]}


def sel(ctx, t):
    d = ctx.read_json(t, "decision", "decision.json")
    if d["outcome"] != "BUILD_NEW" or not d["selected"]:
        raise PolicyDenied("decision is %s: build is blocked" % d["outcome"])
    return d["selected"]


def h_prd(ctx, t):
    p = sel(ctx, t)
    return {"ok": True, "artifacts": [ctx.write_file(t, ctx.task_rel(t, "prd.md"), products.CATALOG[p["slug"]]["prd"].encode())]}


def h_build(ctx, t):
    p = sel(ctx, t)
    cat = products.CATALOG[p["slug"]]
    base = "products/%s" % p["product_id"]
    arts = []
    sdir = os.path.join(ctx.src_dir, cat["src"])
    for fname in sorted(os.listdir(sdir)):
        with open(os.path.join(sdir, fname), "rb") as f:
            arts.append(ctx.write_file(t, "%s/app/%s" % (base, fname), f.read()))
    with open(os.path.join(ctx.src_dir, cat["tests"], "tests.js"), "rb") as f:
        arts.append(ctx.write_file(t, "%s/tests/tests.js" % base, f.read()))
    with ctx.db.tx() as c:
        c.execute("INSERT OR IGNORE INTO product(product_id,slug,name,state,package_id,version,created_at) VALUES (?,?,?,?,?,?,?)",
                  (p["product_id"], p["slug"], p["name"], "BUILT_MOCK", p["package_id"], p["version"], ctx.clock.now()))
        ctx.db.audit("product_registered", "engine", {"slug": p["slug"]}, c)
    return {"ok": True, "artifacts": arts, "product_id": p["product_id"], "slug": p["slug"],
            "note": "app source is hand-written, copied by a deterministic builder (no model generated code)"}


def h_qa(ctx, t):
    p = sel(ctx, t)
    base = "products/%s" % p["product_id"]
    res = run_fixed(ctx, "js_unit", base + "/app/core.js", base + "/tests/tests.js")
    html = ctx.read_file(base + "/app/index.html").decode()
    a11y = {"html_lang": bool(re.search(r"<html[^>]+lang=", html)), "viewport_meta": "name=\"viewport\"" in html}
    ids = re.findall(r"<(?:input|select|textarea)[^>]*\sid=\"([^\"]+)\"", html)
    a11y["unlabelled_fields"] = [i for i in ids if not re.search(r"<label[^>]+for=\"%s\"" % re.escape(i), html)]
    a11y_ok = a11y["html_lang"] and a11y["viewport_meta"] and not a11y["unlabelled_fields"]
    report = {"label": "REAL_LOCAL_RUN", "runner": "osascript JavaScriptCore", "slug": p["slug"],
              "js_unit": {k: res[k] for k in ("total", "passed", "failed")},
              "failed_cases": [r for r in res["results"] if not r["ok"]], "static_a11y": a11y}
    pth = ctx.write_json(t, "qa_report.json", report)
    return {"ok": res["failed"] == 0 and res["total"] > 0 and a11y_ok, "artifacts": [pth], "js_total": res["total"], "js_failed": res["failed"]}


def h_security(ctx, t):
    p = sel(ctx, t)
    base = "products/%s/app" % p["product_id"]
    findings = []
    for fname in ("index.html", "core.js", "app.js"):
        txt = ctx.read_file("%s/%s" % (base, fname)).decode()
        if re.search(r"sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|(password|secret|api[_-]?key)\s*[=:]", txt, re.I):
            findings.append((fname, "possible secret"))
        if re.search(r"https?://", txt):
            findings.append((fname, "external URL reference"))
        if re.search(r"\binnerHTML\b|\beval\s*\(|document\.write|new Function", txt):
            findings.append((fname, "unsafe DOM/eval pattern"))
        if re.search(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|sendBeacon", txt):
            findings.append((fname, "network API use"))
    rep = {"label": "REAL_LOCAL_SCAN", "scope": "regex checks only; not a full SAST/dependency/license scan (those are NOT_RUN)",
           "findings": findings, "dependencies": "none (no packages)"}
    return {"ok": not findings, "artifacts": [ctx.write_json(t, "security_report.json", rep)], "findings": findings}


def h_site(ctx, t):
    p = sel(ctx, t)
    files = gen.site_files(p["slug"])
    problems = gen.check_site(files)
    base = "products/%s/site" % p["product_id"]
    arts = [ctx.write_file(t, "%s/%s" % (base, n), body.encode()) for n, body in sorted(files.items())]
    rep = {"label": "REAL_LOCAL_CHECK", "pages": sorted(files), "problems": problems,
           "not_run": ["lighthouse", "real-browser link crawl", "legal review"], "published": False}
    arts.append(ctx.write_json(t, "site_report.json", rep))
    return {"ok": not problems, "artifacts": arts, "problems": problems}


def h_flutter_scaffold(ctx, t):
    p = sel(ctx, t)
    files = gen.flutter_files(p["slug"])
    base = "products/%s/flutter" % p["product_id"]
    arts = [ctx.write_file(t, "%s/%s" % (base, n), body.encode()) for n, body in sorted(files.items())]
    sdk = shutil.which("flutter")
    rep = {"label": "GENERATED_UNVERIFIED", "flutter_sdk_found": bool(sdk),
           "analyze": "NOT_RUN", "test": "NOT_RUN", "build_apk": "NOT_RUN",
           "reason": "Flutter SDK is not installed; installing it needs founder approval (large download, network)",
           "package_id": p["package_id"], "signing": "none (founder-owned keys, not created)"}
    arts.append(ctx.write_json(t, "flutter_report.json", rep))
    return {"ok": True, "artifacts": arts, "flutter": "scaffold generated; analyze/test/build NOT_RUN"}


def h_release_bundle(ctx, t):
    p = sel(ctx, t)
    base = "products/%s" % p["product_id"]
    rows = ctx.db.conn().execute("SELECT relpath, sha256 FROM artifact WHERE relpath LIKE ? ORDER BY relpath", (base + "/%",)).fetchall()
    qa = ctx.read_json(t, "qa", "qa_report.json")
    sec = ctx.read_json(t, "security", "security_report.json")
    site = ctx.read_json(t, "site", "site_report.json")
    fl = ctx.read_json(t, "flutter_scaffold", "flutter_report.json")
    manifest = {"label": "MOCK_RELEASE_CANDIDATE", "product_id": p["product_id"], "slug": p["slug"], "package_id": p["package_id"],
                "version": p["version"],
                "files": {r["relpath"]: r["sha256"] for r in rows},
                "tests": {"js_unit": qa["js_unit"]},
                "site": {"pages": site["pages"], "problems": len(site["problems"]), "published": False},
                "flutter": {k: fl[k] for k in ("label", "analyze", "test", "build_apk")}, "security": {"findings": len(sec["findings"]), "scope": sec["scope"]},
                "tools": {"python": sys.version.split()[0], "js_runtime": "macOS JavaScriptCore via osascript"},
                "license": "none declared (prototype); no third-party dependencies", "git_commit": "none (not a git repo)",
                "demand_validated": False, "publicly_deployed": False}
    data = json.dumps(manifest, indent=2, sort_keys=True).encode()
    pth = ctx.write_file(t, ctx.task_rel(t, "release_manifest.json"), data)
    return {"ok": True, "artifacts": [pth], "manifest_sha256": sha256(data)}


def h_deploy_mock(ctx, t):
    p = sel(ctx, t)
    manifest_rel = "artifacts/%s/release_bundle/release_manifest.json" % ctx.cycle_key(t)
    msha = sha256(ctx.read_file(manifest_rel))
    action, target = "deploy_static_site", "mock-hosting/" + p["slug"]
    digest = sha256(json.dumps({"action": action, "target": target, "manifest": msha}, sort_keys=True).encode())
    key = "mock-hosting:%s:%s" % (target, digest[:16])
    if outbox.get(ctx, key) is None:
        ap = ctx.approvals.latest(t["id"], action)
        if ap is None or ap["status"] in ("EXPIRED", "INVALIDATED"):
            ctx.approvals.request(t["id"], action, target, digest, msha)
            raise WaitingApproval("founder approval required (MOCK deploy)")
        if ap["status"] == "DENIED":
            raise PolicyDenied("approval denied by founder; not retried")
        if ap["status"] == "PENDING":
            raise WaitingApproval("approval pending")
        with ctx.db.tx() as c:
            ok, why = ctx.approvals.consume(c, ap["id"], action, target, digest, msha)
            if ok:
                c.execute("INSERT INTO outbox(idem_key,action,target,digest,status,approval_id,created_at) VALUES (?,?,?,?,?,?,?)",
                          (key, action, target, digest, "PENDING", ap["id"], ctx.clock.now()))
        if not ok:
            raise PolicyDenied(why)
    receipt = outbox.send(ctx, key, lambda: ctx.hosting.deploy(key, digest, target))
    with ctx.db.tx() as c:
        c.execute("INSERT OR IGNORE INTO release(product_id,version,manifest_sha,channel,state,mock,created_at) VALUES (?,?,?,?,?,1,?)",
                  (p["product_id"], p["version"], msha, "web", "DEPLOYED_MOCK", ctx.clock.now()))
    return {"ok": True, "receipt": receipt, "publicly_deployed": False,
            "note": "MOCK receipt: nothing was deployed anywhere"}


def gated(ctx, t, action, target, payload, msha, scope, provider, send):
    """Generic approval-gated outward action: request -> founder decides -> single-use consume -> outbox send."""
    digest = sha256(json.dumps({"action": action, "target": target, "payload": payload}, sort_keys=True).encode())
    key = "%s:%s:%s" % (scope, target, digest[:16])
    if outbox.get(ctx, key) is None:
        ap = ctx.approvals.latest(t["id"], action)
        if ap is None or ap["status"] in ("EXPIRED", "INVALIDATED"):
            ctx.approvals.request(t["id"], action, target, digest, msha, scope=scope)
            raise WaitingApproval("founder approval required (%s)" % scope)
        if ap["status"] == "DENIED":
            raise PolicyDenied("approval denied by founder; not retried")
        if ap["status"] == "PENDING":
            raise WaitingApproval("approval pending")
        with ctx.db.tx() as c:
            ok, why = ctx.approvals.consume(c, ap["id"], action, target, digest, msha)
            if ok:
                c.execute("INSERT INTO outbox(idem_key,action,target,digest,status,approval_id,created_at) VALUES (?,?,?,?,?,?,?)",
                          (key, action, target, digest, "PENDING", ap["id"], ctx.clock.now()))
        if not ok:
            raise PolicyDenied(why)
    return outbox.send(ctx, key, lambda: send(key, digest), provider=provider), digest


def _manifest(ctx, t):
    rel = "artifacts/%s/release_bundle/release_manifest.json" % ctx.cycle_key(t)
    data = ctx.read_file(rel)
    return json.loads(data), sha256(data)


def h_video(ctx, t):
    p = sel(ctx, t)
    scenes = products.VIDEO[p["slug"]]
    base = "products/%s" % p["product_id"]
    spec = {"html": base + "/app/index.html", "readDir": base + "/app", "title": p["name"],
            "scenes": [{"js": js, "caption": cap, "seconds": secs} for js, cap, secs in scenes]}
    probe, files = run_video(ctx, spec)
    problems = gen.validate_video(probe, scenes)
    srt, vtt = gen.captions(scenes)
    mk = base + "/marketing"
    arts = [ctx.write_file(t, mk + "/demo.mp4", files["demo.mp4"]), ctx.write_file(t, mk + "/thumbnail.png", files["thumbnail.png"]),
            ctx.write_file(t, mk + "/captions.srt", srt.encode()), ctx.write_file(t, mk + "/captions.vtt", vtt.encode())]
    script = {"label": "MOCK_DEMO", "product": p["slug"], "scenes": [{"caption": c, "seconds": sx} for _, c, sx in scenes],
              "footage": "snapshots of the generated app in an offline WebKit view with sample data"}
    rights = {"music": "none", "voice_over": "none (no TTS installed; video is silent with burned-in captions)", "stock_footage": "none",
              "third_party_assets": "none", "fonts": "macOS system font (rendered, not redistributed)",
              "ai_disclosure": "Video assembled by an automated local pipeline from the real app UI; sample data is synthetic.",
              "publishing_rights": "not applicable: nothing is published"}
    arts += [ctx.write_json(t, "video_script.json", script), ctx.write_json(t, "video_rights.json", rights),
             ctx.write_json(t, "video_report.json", {"label": "REAL_LOCAL_RENDER", "probe": probe, "problems": problems, "published": False})]
    return {"ok": not problems, "artifacts": arts, "problems": problems, "duration": probe.get("duration")}


def h_store_pack(ctx, t):
    p = sel(ctx, t)
    man, msha = _manifest(ctx, t)
    pack = gen.store_pack(p["slug"])
    problems = gen.check_listing(pack["listing.json"])
    vr = ctx.read_json(t, "video", "video_report.json")
    rollback = ("# Rollback plan (%s %s)\n\nOwner: founder. Previous known-good version: none yet (first release).\n\n"
                "Triggers: crash or data-loss report, failed deploy verification, wrong content live.\n\n"
                "Steps (web): 1) pause the factory (dashboard Pause or `factory pause`); 2) redeploy the previous manifest "
                "(needs a fresh founder approval; approvals are single-use); 3) run verify_deploy again; 4) post a status note only after the founder reviews it.\n"
                "Steps (store): halt the staged rollout in the store console (founder-owned account; the factory cannot do this).\n\n"
                "Not built: automated rollback execution. This is a plan only.\n" % (p["name"], p["version"]))
    checklist = ["Founder reviews listing text and every claim",
                 "Founder creates the store developer account and app (factory never creates accounts)",
                 "Founder performs the first manual upload (store rules)",
                 "Founder verifies data-safety answers against the final build",
                 "Founder publishes the reviewed privacy page and supplies a support contact",
                 "Founder confirms signing keys are founder-owned (none exist)",
                 "Founder decides price and distribution (none set)"]
    arts = [ctx.write_json(t, "listing.json", pack["listing.json"]), ctx.write_json(t, "data_safety_draft.json", pack["data_safety_draft.json"]),
            ctx.write_file(t, ctx.task_rel(t, "rollback_plan.md"), rollback.encode()),
            ctx.write_file(t, ctx.task_rel(t, "founder_checklist.md"), ("# Founder checklist (MOCK)\n\n" + "\n".join("- [ ] " + c for c in checklist) + "\n").encode()),
            ctx.write_json(t, "store_pack_manifest.json", {"label": "MOCK_STORE_PACK", "release_manifest_sha": msha, "video_ok": not vr["problems"],
                                                           "listing_problems": problems, "screenshots": "NOT_GENERATED (use the video thumbnail only; capture device screenshots manually)",
                                                           "package_id_registered": False})]
    return {"ok": not problems, "artifacts": arts, "problems": problems, "release_manifest_sha": msha}


def h_verify_deploy(ctx, t):
    p = sel(ctx, t)
    man, msha = _manifest(ctx, t)
    row = ctx.db.conn().execute("SELECT * FROM outbox WHERE action='deploy_static_site' AND target=? AND status='SENT' ORDER BY id DESC LIMIT 1",
                                ("mock-hosting/" + p["slug"],)).fetchone()
    problems = []
    if row is None:
        problems.append("no SENT deploy record in the outbox")
    else:
        receipt = json.loads(row["receipt"])
        prov = ctx.hosting.reconcile(row["idem_key"])           # separate query to the (mock) provider, not the receipt we were handed
        if prov is None: problems.append("provider has no record of the deploy")
        elif prov["deployment_id"] != receipt["deployment_id"]: problems.append("provider deployment id differs from receipt")
        if not receipt.get("mock") or receipt.get("publicly_deployed"): problems.append("receipt must be labelled mock and not public")
        if row["digest"][:8] not in receipt["url"]: problems.append("receipt url does not carry the approved digest")
    for rel, sha in man["files"].items():                        # re-hash what would be served
        if sha256(ctx.read_file(rel)) != sha: problems.append("file hash differs from manifest: " + rel)
    rep = {"label": "MOCK_DEPLOY_VERIFICATION", "independent_checks": ["provider record queried separately", "files re-hashed from artifact store", "receipt labelled mock"],
           "problems": problems, "verified": not problems, "publicly_reachable": False, "note": "a real deploy would also need an HTTP fetch check; not possible in zero-network mock"}
    if not problems:
        with ctx.db.tx() as c:
            c.execute("UPDATE release SET state='VERIFIED_MOCK' WHERE product_id=? AND version=? AND channel='web'", (p["product_id"], p["version"]))
            c.execute("UPDATE product SET state='DEPLOYED_MOCK_VERIFIED' WHERE product_id=?", (p["product_id"],))
    return {"ok": not problems, "artifacts": [ctx.write_json(t, "deploy_verification.json", rep)], "problems": problems}


def h_play_mock(ctx, t):
    p = sel(ctx, t)
    man, msha = _manifest(ctx, t)
    if ctx.db.get_control("manual_done:%d" % t["id"]) != "1":
        raise ManualSetupRequired("Founder must create the store developer account + app and do the FIRST upload manually (store rule; factory never creates accounts)")
    pl = ctx.play
    st = pl.state(p["product_id"], p["version"])
    if st is None: st = pl.transition(p["product_id"], p["version"], "DRAFT", msha)
    if st == "DRAFT": st = pl.transition(p["product_id"], p["version"], "UPLOADED")
    if st == "UPLOADED":
        pack_sha = sha256(ctx.read_file("artifacts/%s/store_pack/store_pack_manifest.json" % ctx.cycle_key(t)))
        gated(ctx, t, "submit_to_store_review", "mock-play/" + p["slug"], {"release": msha, "store_pack": pack_sha}, msha, "mock-play", "mock-play",
              lambda key, digest: {"mock": True, "state": pl.transition(p["product_id"], p["version"], "SUBMITTED")})
        st = pl.state(p["product_id"], p["version"])
    return {"ok": True, "play_state": st, "live": st == "LIVE",
            "note": "SUBMITTED is not LIVE: the store (not the factory) decides review outcome; nothing was sent anywhere"}


def h_social_draft(ctx, t):
    p = sel(ctx, t)
    chans = _load(os.path.join(ctx.fixtures_dir, "social_channels.json")); chans.pop("_note", None)
    vr = ctx.read_json(t, "video", "video_report.json")
    posts, manual, problems = [], [], []
    for ch, cfg in sorted(chans.items()):
        text = gen.post_text(p["slug"], ch)
        probs = gen.check_post(text, cfg["char_limit"])
        if probs: problems += ["%s: %s" % (ch, x) for x in probs]; continue
        if not set(cfg["required_scopes"]) <= set(cfg["granted_scopes"]):
            manual.append({"channel": ch, "text": text, "missing_scopes": sorted(set(cfg["required_scopes"]) - set(cfg["granted_scopes"]))})
            continue
        posts.append({"channel": ch, "text": text, "content_digest": sha256(text.encode()),
                      "video_sha256": sha256(ctx.read_file("products/%s/marketing/demo.mp4" % p["product_id"])) if ch == "shorts_mock" else None})
    arts = [ctx.write_json(t, "posts.json", {"label": "MOCK_DRAFTS", "posts": posts, "manual": manual, "video_ok": not vr["problems"]})]
    for m in manual:
        pack = ("# Manual post pack: %s\n\nThe factory lacks the scopes %s for this channel, so it will NOT post. Post this by hand if you approve.\n\n---\n%s\n---\n"
                "Attach: demo.mp4 / thumbnail.png from the marketing folder. Disclose: demo video is AI-assisted, sample data is synthetic.\n" % (m["channel"], m["missing_scopes"], m["text"]))
        arts.append(ctx.write_file(t, ctx.task_rel(t, "manual_post_%s.md" % m["channel"]), pack.encode()))
    return {"ok": not problems and bool(posts), "artifacts": arts, "problems": problems, "automatable": [x["channel"] for x in posts], "manual": [m["channel"] for m in manual]}


def h_social_mock(ctx, t):
    p = sel(ctx, t)
    man, msha = _manifest(ctx, t)
    posts = ctx.read_json(t, "social_draft", "posts.json")["posts"]
    when = ctx.clock.now() + 7 * 86400
    def send(key, digest):
        out = []
        for x in posts:
            out.append(ctx.social.schedule(p["product_id"], x["channel"], x["content_digest"], str(when), "%s:%s" % (key, x["channel"]), ctx.clock.now()))
        return {"mock": True, "scheduled": out}
    receipt, _ = gated(ctx, t, "schedule_social_posts", "mock-social/" + p["slug"],
                       [{"channel": x["channel"], "digest": x["content_digest"]} for x in posts], msha, "mock-social", "mock-social", send)
    return {"ok": True, "receipt": receipt, "published": False, "note": "MOCK: posts are SCHEDULED in a fake provider; nothing was posted anywhere"}


HANDLERS = {"research": h_research, "verify_evidence": h_verify_evidence, "score": h_score, "decision": h_decision,
            "prd": h_prd, "build": h_build, "site": h_site, "flutter_scaffold": h_flutter_scaffold, "video": h_video, "store_pack": h_store_pack, "verify_deploy": h_verify_deploy, "play_mock": h_play_mock, "social_draft": h_social_draft, "social_mock": h_social_mock, "qa": h_qa, "security": h_security,
            "release_bundle": h_release_bundle, "deploy_mock": h_deploy_mock}
