"""Localhost dashboard + /api/v1. Stdlib only. 127.0.0.1, token login, CSRF, Host check, rate limit."""
import hmac
import html
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import scheduler
from .errors import PolicyDenied

SESSION_TTL = 3600
MAX_FAILS = 5
ALLOWED_HOSTS = ("127.0.0.1", "localhost")


def load_token(ctx):
    path = os.path.join(ctx.root, ".dashboard_token")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(24))
    return open(path).read().strip()


def e(x):
    return html.escape("" if x is None else str(x))


def rows(ctx, sql, *a):
    return [dict(r) for r in ctx.db.conn().execute(sql, a)]


def make_server(ctx, port=0):
    token = load_token(ctx)
    sessions, state = {}, {"fails": 0}

    class H(BaseHTTPRequestHandler):
        server_version = "FactoryDash/0.1"

        def log_message(self, *a):
            pass

        # ---- helpers
        def send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def js(self, code, obj, headers=None):
            self.send(code, json.dumps(obj, default=str), "application/json", headers)

        def host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ALLOWED_HOSTS

        def session(self):
            m = re.search(r"sid=([A-Za-z0-9_\-]+)", self.headers.get("Cookie") or "")
            s = sessions.get(m.group(1)) if m else None
            if s and s["exp"] > ctx.clock.now():
                return s
            return None

        def body(self):
            n = min(int(self.headers.get("Content-Length") or 0), 65536)
            return self.rfile.read(n).decode() if n else ""

        # ---- routing
        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

        def route(self, method):
            if not self.host_ok():
                return self.js(403, {"error": "host not allowed"})
            path = urlparse(self.path)
            p, q = path.path, parse_qs(path.query)
            try:
                if p == "/api/v1/health":
                    return self.js(200, {"status": "ok", "mode": ctx.cfg.mode, "label": "MOCK"})
                if p == "/login":
                    return self.login(method)
                s = self.session()
                if s is None:
                    if p.startswith("/api/"):
                        return self.js(401, {"error": "authentication required"})
                    return self.send(302, "", headers={"Location": "/login"})
                if method == "POST":
                    given = self.headers.get("X-CSRF-Token")
                    raw = self.body()
                    form = {k: v[0] for k, v in parse_qs(raw).items()} if "json" not in (self.headers.get("Content-Type") or "") else {}
                    given = given or form.get("csrf")
                    if not given or not hmac.compare_digest(given, s["csrf"]):
                        return self.js(403, {"error": "CSRF token missing or invalid"})
                    return self.post(p, raw, form, s)
                return self.get(p, q, s)
            except PolicyDenied as ex:
                return self.js(403, {"error": str(ex)})
            except KeyError:
                return self.js(404, {"error": "not found"})

        def login(self, method):
            if method == "GET":
                return self.send(200, "<!doctype html><title>Login</title><h1>Founder login (MOCK factory)</h1>"
                                 "<form method=post><label>Token <input name=token type=password autocomplete=off></label>"
                                 "<button>Sign in</button></form><p>Token is in the workspace file .dashboard_token</p>")
            if state["fails"] >= MAX_FAILS:
                return self.js(429, {"error": "too many failed logins; restart the server"})
            form = {k: v[0] for k, v in parse_qs(self.body()).items()}
            if not hmac.compare_digest(form.get("token", ""), token):
                state["fails"] += 1
                return self.js(401, {"error": "bad token"})
            sid, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
            sessions[sid] = {"csrf": csrf, "exp": ctx.clock.now() + SESSION_TTL}
            self.send(302, "", headers={"Location": "/", "Set-Cookie": "sid=%s; HttpOnly; SameSite=Strict; Path=/" % sid})

        def page(self, q, key, default=50):
            lim = min(int(q.get("limit", [default])[0]), 100)
            off = max(int(q.get("offset", [0])[0]), 0)
            return lim, off

        def get(self, p, q, s):
            lim, off = self.page(q, "limit")
            if p == "/":
                return self.send(200, render_dashboard(ctx, s["csrf"]))
            if p == "/api/v1/session":
                return self.js(200, {"csrf": s["csrf"], "expires_in": SESSION_TTL})
            if p == "/api/v1/capabilities":
                return self.js(200, {"mode": ctx.cfg.mode, "label": "MOCK", "zero_cost": True, "network": "no external connectors (dashboard process does not install the egress guard)",
                                     "providers": {"model": "mock", "hosting": "mock", "play": "mock", "social": "mock"}})
            if p == "/api/v1/config":
                return self.js(200, {k: v for k, v in ctx.cfg.__dict__.items() if k != "workspace_root"})
            if p == "/api/v1/cycles":
                return self.js(200, rows(ctx, "SELECT * FROM cycle ORDER BY id DESC LIMIT ? OFFSET ?", lim, off))
            if p == "/api/v1/tasks":
                return self.js(200, rows(ctx, "SELECT id,cycle_id,name,role,status,attempts,error_code FROM task ORDER BY id LIMIT ? OFFSET ?", lim, off))
            if p == "/api/v1/approvals":
                return self.js(200, rows(ctx, "SELECT id,task_id,action,target,status,expires_at,artifact_sha256 FROM approval ORDER BY created_at DESC LIMIT ? OFFSET ?", lim, off))
            if p == "/api/v1/audit":
                return self.js(200, rows(ctx, "SELECT * FROM audit_event ORDER BY id DESC LIMIT ? OFFSET ?", lim, off))
            if p == "/api/v1/quota":
                return self.js(200, ctx.quota.snapshot())
            if p == "/api/v1/products":
                return self.js(200, rows(ctx, "SELECT * FROM product"))
            m = re.fullmatch(r"/api/v1/products/([\w\-]+)/(metrics|releases)", p)
            if m:
                t = "metric_snapshot" if m.group(2) == "metrics" else "release"
                return self.js(200, rows(ctx, "SELECT * FROM %s WHERE product_id=?" % t, m.group(1)))
            raise KeyError(p)

        def post(self, p, raw, form, s):
            ctx.policy.require_tools()
            if p == "/api/v1/cycles":
                key = self.headers.get("Idempotency-Key")
                if not key:
                    return self.js(400, {"error": "Idempotency-Key header required"})
                prev = ctx.db.conn().execute("SELECT response FROM idempotency WHERE key=?", (key,)).fetchone()
                if prev:
                    return self.js(200, json.loads(prev[0]), {"Idempotent-Replay": "true"})
                body = json.loads(raw or "{}")
                if body.get("dry_run", True):
                    resp = {"dry_run": True, "writes": "none", "plan": ctx.engine.dry_run_plan()}
                else:
                    cyc, created, why = scheduler.trigger_cycle(ctx)
                    resp = {"dry_run": False, "cycle": cyc["cycle_key"], "created": created, "reason": why}
                with ctx.db.tx() as c:
                    c.execute("INSERT OR IGNORE INTO idempotency VALUES (?,?)", (key, json.dumps(resp)))
                return self.js(200, resp)
            m = re.fullmatch(r"/(?:api/v1/)?approvals/([\w\-]+)/(approve|deny)", p)
            if m:
                ctx.approvals.decide(m.group(1), m.group(2) == "approve", actor="founder")
                if p.startswith("/api/"):
                    return self.js(200, {"id": m.group(1), "decision": m.group(2)})
                return self.send(302, "", headers={"Location": "/"})
            if p in ("/api/v1/pause", "/api/v1/resume"):
                ctx.db.set_control("paused", "1" if p.endswith("pause") else "0")
                return self.js(200, {"paused": p.endswith("pause")})
            raise KeyError(p)

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.token = token
    return srv


def render_dashboard(ctx, csrf):
    r = lambda sql, *a: rows(ctx, sql, *a)
    cyc = r("SELECT * FROM cycle ORDER BY id DESC LIMIT 5")
    tasks = r("SELECT t.* FROM task t WHERE cycle_id=(SELECT MAX(id) FROM cycle) ORDER BY id")
    appr = r("SELECT * FROM approval ORDER BY created_at DESC LIMIT 10")
    prods = r("SELECT * FROM product")
    rels = r("SELECT * FROM release ORDER BY id DESC LIMIT 10")
    soc = r("SELECT * FROM social_post ORDER BY id DESC LIMIT 10")
    mets = r("SELECT * FROM metric_snapshot ORDER BY id DESC LIMIT 20")
    iss = r("SELECT * FROM issue ORDER BY id DESC LIMIT 10")
    aud = r("SELECT * FROM audit_event ORDER BY id DESC LIMIT 15")

    def tbl(head, items, keys):
        if not items:
            return "<p><em>No data (unknown, not zero).</em></p>"
        h = "".join("<th>%s</th>" % e(k) for k in head)
        b = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % e(i.get(k)) for k in keys) for i in items)
        return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (h, b)

    appr_html = ""
    for a in appr:
        btn = ""
        if a["status"] == "PENDING":
            btn = ("".join('<form method=post action="/approvals/%s/%s" style="display:inline">'
                           '<input type=hidden name=csrf value="%s"><button>%s</button></form>' % (e(a["id"]), act, e(csrf), act.title())
                           for act in ("approve", "deny")))
        appr_html += ("<tr><td>%s</td><td>%s</td><td>%s</td><td><code>%s</code></td><td>%s</td><td>%s</td></tr>"
                      % (e(a["id"]), e(a["action"]), e(a["target"]), e(a["artifact_sha256"][:16]), e(a["status"]), btn))
    paused = ctx.policy.paused()
    return """<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Factory dashboard (MOCK)</title><style>body{font:15px system-ui;margin:16px;max-width:1100px}table{border-collapse:collapse;width:100%%;margin:6px 0 18px}
td,th{border:1px solid #ccc;padding:4px 8px;text-align:left;font-size:13px}.mock{background:#fff4d6;border:2px solid #c9a227;padding:8px 12px;font-weight:700}
button{min-height:32px;padding:2px 12px}h2{margin-top:24px}</style></head><body>
<div class=mock role=status>MOCK MODE: mode=%s, zero-cost=true, no external connectors configured. NOT publicly deployed. Mock receipts are not real.</div>
<h1>AI Startup Factory</h1>
<p>Paused: <b>%s</b> &middot; Kill switch: <b>%s</b>
<form method=post action="/api/v1/%s" style="display:inline"><input type=hidden name=csrf value="%s"><button>%s</button></form></p>
<h2>Cycles</h2>%s<h2>Tasks (latest cycle)</h2>%s
<h2>Approvals queue</h2><table><thead><tr><th>id</th><th>action</th><th>exact target</th><th>artifact sha256</th><th>status</th><th>decision</th></tr></thead><tbody>%s</tbody></table>
<h2>Products and release states</h2>%s%s
<h2>Marketing calendar (MOCK posts)</h2>%s
<h2>Metrics (SYNTHETIC fixtures; null shown as unknown)</h2>%s
<h2>Issues</h2>%s<h2>Quota ledger</h2>%s<h2>Audit (latest)</h2>%s
</body></html>""" % (
        e(ctx.cfg.mode), e(paused), e(ctx.policy.kill_active()), "resume" if paused else "pause", e(csrf), "Resume" if paused else "Pause",
        tbl(["key", "kind", "status", "label", "coalesced_missed"], cyc, ["cycle_key", "kind", "status", "label", "coalesced_missed"]),
        tbl(["task", "role", "status", "attempts", "note"], tasks, ["name", "role", "status", "attempts", "error_code"]),
        appr_html or "<tr><td colspan=6><em>none</em></td></tr>",
        tbl(["slug", "state", "version", "package"], prods, ["slug", "state", "version", "package_id"]),
        tbl(["product", "version", "channel", "state", "mock"], rels, ["product_id", "version", "channel", "state", "mock"]),
        tbl(["channel", "status", "scheduled_for", "mock"], soc, ["channel", "status", "scheduled_for", "mock"]),
        tbl(["as_of", "metric", "value", "num", "den", "status"], mets, ["as_of", "name", "value", "numerator", "denominator", "status"]),
        tbl(["severity", "title", "status"], iss, ["severity", "title", "status"]),
        tbl(["provider", "allowance", "used"], ctx.quota.snapshot(), ["provider", "allowance", "used"]),
        tbl(["ts", "actor", "event"], aud, ["ts", "actor", "event"]))
