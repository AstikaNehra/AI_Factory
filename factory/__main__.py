import argparse
import json
import os
import sys

from . import netguard, report, scheduler, testrun
from .config import Config
from .context import PKG_ROOT, Context


def main(argv=None):
    from .errors import PolicyDenied
    try:
        return _main(argv)
    except PolicyDenied as e:
        print("DENIED (by policy, not a crash):", e)
        return 3


def _main(argv=None):
    ap = argparse.ArgumentParser(prog="factory", description="AI Startup Factory: LOCAL_MOCK prototype")
    ap.add_argument("--workspace", required=True, help="absolute workspace root (the only place files are written)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--mode", default="LOCAL_MOCK"); i.add_argument("--attest", action="store_true")
    for n in ("status", "dry-run", "work", "serve", "backup", "approvals", "pause", "resume", "kill", "report", "test"):
        sub.add_parser(n)
    r = sub.add_parser("run"); r.add_argument("--hosting-mode", default="ok", choices=["ok", "timeout_after_apply", "fail_before_apply"])
    for n in ("approve", "deny"):
        x = sub.add_parser(n); x.add_argument("approval_id")
    md = sub.add_parser("manual-done"); md.add_argument("task_id", type=int)
    sub.add_parser("maintenance"); sub.add_parser("bugfix-drill"); sub.add_parser("portfolio")
    rc = sub.add_parser("reconcile"); rc.add_argument("task_id", type=int)
    a = ap.parse_args(argv)
    ws = os.path.realpath(a.workspace)
    cfg_path = os.path.join(ws, "config.json")
    if a.cmd == "init":
        os.makedirs(ws, exist_ok=True)
        Config(mode=a.mode, environment_attested=a.attest, workspace_root=ws).validate().dump(cfg_path)
        print("wrote", cfg_path, "mode=%s attested=%s" % (a.mode, a.attest)); return 0
    cfg = Config.load(cfg_path)
    if cfg.mode == "DESIGN_ONLY":
        print("DESIGN_ONLY: tools denied."); return 2
    if a.cmd != "serve":
        netguard.install()
    ctx = Context(cfg, hosting_mode=getattr(a, "hosting_mode", "ok"))
    e = ctx.engine
    if a.cmd == "dry-run":
        print(json.dumps({"mode": cfg.mode, "label": "MOCK", "writes": "none", "plan": e.dry_run_plan()}, indent=2))
    elif a.cmd == "run":
        cyc, created, why = scheduler.trigger_cycle(ctx)
        print("cycle %s created=%s (%s)" % (cyc["cycle_key"], created, why)); e.run_until_idle(); _status(ctx)
    elif a.cmd == "serve":
        from . import dashboard
        srv = dashboard.make_server(ctx, int(os.environ.get("FACTORY_PORT", "8787")))
        print("dashboard on http://127.0.0.1:%d  (token in %s/.dashboard_token)" % (srv.server_address[1], ws))
        srv.serve_forever()
    elif a.cmd == "backup":
        from . import backup
        print("backup:", backup.backup(ctx))
    elif a.cmd == "maintenance":
        from . import maintenance
        cyc, created, why = maintenance.trigger_maintenance(ctx, "operator"); print("maintenance %s created=%s (%s)" % (cyc["cycle_key"], created, why)); e.run_until_idle(); _status(ctx)
    elif a.cmd == "bugfix-drill":
        from . import maintenance
        r = maintenance.bugfix_drill(ctx); print(json.dumps({k: r[k] for k in ("ok", "version", "release_approval", "note")}, indent=2))
    elif a.cmd == "portfolio":
        from . import maintenance
        print(json.dumps(maintenance.portfolio_decision(ctx), indent=2))
    elif a.cmd == "manual-done":
        e.mark_manual_done(a.task_id); print("recorded: founder completed the manual step for task", a.task_id)
    elif a.cmd == "work":
        e.run_until_idle(); _status(ctx)
    elif a.cmd == "status":
        _status(ctx)
    elif a.cmd == "approvals":
        for r in ctx.db.conn().execute("SELECT id,action,target,status,artifact_sha256 FROM approval"):
            print(dict(r))
    elif a.cmd in ("approve", "deny"):
        ctx.approvals.decide(a.approval_id, a.cmd == "approve", actor="founder"); print(a.cmd, "ok", a.approval_id)
    elif a.cmd == "reconcile":
        print("reconcile ->", e.reconcile_task(a.task_id))
    elif a.cmd in ("pause", "resume"):
        ctx.db.set_control("paused", "1" if a.cmd == "pause" else "0"); print(a.cmd, "ok")
    elif a.cmd == "kill":
        ctx.db.set_control("kill", "1"); print("kill switch ON")
    elif a.cmd == "report":
        text = report.build(ctx, os.path.join(ws, "reports", "test_results.json"))
        os.makedirs(os.path.join(ws, "reports"), exist_ok=True)
        with open(os.path.join(ws, "reports", "REPORT.md"), "w") as f:
            f.write(text)
        print(text)
    elif a.cmd == "test":
        netguard.uninstall()
        return testrun.run(PKG_ROOT, os.path.join(ws, "reports", "test_results.json"))
    return 0


def _status(ctx):
    c = ctx.db.conn()
    for cy in c.execute("SELECT * FROM cycle ORDER BY id DESC LIMIT 1"):
        print("[MOCK] cycle", cy["cycle_key"], cy["status"], cy["kind"])
    for t in c.execute("SELECT id,name,status,attempts,error_code FROM task WHERE cycle_id=(SELECT MAX(id) FROM cycle) ORDER BY id"):
        print("  #%d %-16s %-18s attempts=%d %s" % (t["id"], t["name"], t["status"], t["attempts"], t["error_code"] or ""))
    print("  deployment: NOT publicly deployed (mock only)")


if __name__ == "__main__":
    sys.exit(main())
