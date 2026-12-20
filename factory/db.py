import json
import re
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS control(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cycle(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cycle_key TEXT NOT NULL UNIQUE, slot INTEGER NOT NULL,
  status TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'BUILD', label TEXT NOT NULL DEFAULT 'MOCK', coalesced_missed INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS task(
  id INTEGER PRIMARY KEY AUTOINCREMENT, cycle_id INTEGER NOT NULL REFERENCES cycle(id),
  name TEXT NOT NULL, role TEXT NOT NULL, deps TEXT NOT NULL, status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until REAL, retry_at REAL,
  error_code TEXT, result TEXT, idempotency_key TEXT NOT NULL UNIQUE, updated_at REAL);
CREATE TABLE IF NOT EXISTS approval(
  id TEXT PRIMARY KEY, task_id INTEGER, actor TEXT NOT NULL, scope TEXT NOT NULL, action TEXT NOT NULL,
  target TEXT NOT NULL, content_digest TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
  cost_ceiling_inr INTEGER NOT NULL, expires_at REAL NOT NULL, nonce TEXT NOT NULL,
  policy_version TEXT NOT NULL, status TEXT NOT NULL, sig TEXT NOT NULL, created_at REAL NOT NULL, decided_at REAL);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT NOT NULL UNIQUE, action TEXT, target TEXT, digest TEXT,
  status TEXT NOT NULL, receipt TEXT, attempts INTEGER NOT NULL DEFAULT 0, approval_id TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS artifact(
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, relpath TEXT NOT NULL UNIQUE,
  sha256 TEXT NOT NULL, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit_event(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL,
  payload TEXT NOT NULL, mock INTEGER NOT NULL DEFAULT 1);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_event
  BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_event
  BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TABLE IF NOT EXISTS idempotency(key TEXT PRIMARY KEY, response TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_quota(provider TEXT PRIMARY KEY, allowance INTEGER, used INTEGER NOT NULL DEFAULT 0, reported_at REAL);
CREATE TABLE IF NOT EXISTS product(
  product_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL, state TEXT NOT NULL,
  package_id TEXT NOT NULL, version TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS release(
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, version TEXT NOT NULL, manifest_sha TEXT NOT NULL,
  channel TEXT NOT NULL, state TEXT NOT NULL, mock INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL,
  UNIQUE(product_id, version, channel));
CREATE TABLE IF NOT EXISTS social_post(
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, channel TEXT NOT NULL, idem_key TEXT NOT NULL UNIQUE,
  content_digest TEXT NOT NULL, status TEXT NOT NULL, provider_id TEXT, scheduled_for TEXT, mock INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS metric_snapshot(
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, as_of TEXT NOT NULL, name TEXT NOT NULL,
  value REAL, numerator INTEGER, denominator INTEGER, status TEXT NOT NULL, source TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS feedback_item(
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, text TEXT NOT NULL, category TEXT, severity TEXT,
  status TEXT NOT NULL, reply_draft TEXT, reply_status TEXT NOT NULL DEFAULT 'NONE', synthetic INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS issue(
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, feedback_id INTEGER, severity TEXT NOT NULL,
  title TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS idea(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, pain TEXT NOT NULL, audience TEXT NOT NULL, workaround TEXT,
  desired_outcome TEXT, urgency TEXT, constraints TEXT, source TEXT NOT NULL, status TEXT NOT NULL,
  fingerprint TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS mock_provider_deploy(idem_key TEXT PRIMARY KEY, receipt TEXT NOT NULL);
"""

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
    r"(?i:password|secret|token|api[_-]?key)\s*[=:]\s*\S+)")


def redact(text):
    return _SECRET.sub("[REDACTED]", text)


class DB:
    def __init__(self, path, clock):
        self.path = path
        self.clock = clock
        self._tl = threading.local()
        c = self.conn()
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        cols = [r[1] for r in c.execute("PRAGMA table_info(cycle)")]
        if "kind" not in cols:
            c.execute("ALTER TABLE cycle ADD COLUMN kind TEXT NOT NULL DEFAULT 'BUILD'")

    def conn(self):
        c = getattr(self._tl, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            self._tl.c = c
        return c

    @contextmanager
    def tx(self):
        c = self.conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        else:
            c.execute("COMMIT")

    def audit(self, event, actor, payload=None, conn=None):
        text = redact(json.dumps(payload or {}, sort_keys=True, default=str))
        sql = "INSERT INTO audit_event(ts,actor,event,payload,mock) VALUES (?,?,?,?,1)"
        args = (self.clock.now(), actor, event, text)
        if conn is not None:
            conn.execute(sql, args)
        else:
            self.conn().execute(sql, args)

    def get_control(self, k, default=None):
        r = self.conn().execute("SELECT v FROM control WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

    def set_control(self, k, v):
        self.conn().execute("INSERT INTO control(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
