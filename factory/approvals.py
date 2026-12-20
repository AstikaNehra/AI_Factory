import hashlib
import hmac
import json
import os
import secrets
import uuid

from .errors import PolicyDenied
from .policy import POLICY_VERSION


def load_key(path):
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    with open(path, "rb") as f:
        return f.read()


def _sign(key, f):
    blob = json.dumps([f["id"], f["task_id"], f["scope"], f["action"], f["target"], f["content_digest"],
                       f["artifact_sha256"], f["cost_ceiling_inr"], f["expires_at"], f["nonce"],
                       f["policy_version"]], separators=(",", ":"))
    return hmac.new(key, blob.encode(), hashlib.sha256).hexdigest()


class Approvals:
    def __init__(self, db, clock, key):
        self.db, self.clock, self.key = db, clock, key

    def request(self, task_id, action, target, content_digest, artifact_sha256, ttl=86400, scope="mock-deploy"):
        f = dict(id="appr-" + uuid.uuid4().hex[:12], task_id=task_id, scope=scope, action=action, target=target,
                 content_digest=content_digest, artifact_sha256=artifact_sha256, cost_ceiling_inr=0,
                 expires_at=self.clock.now() + ttl, nonce=secrets.token_hex(8), policy_version=POLICY_VERSION)
        now = self.clock.now()
        with self.db.tx() as c:
            c.execute("INSERT INTO approval VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                      (f["id"], task_id, "agent", scope, action, target, content_digest, artifact_sha256, 0,
                       f["expires_at"], f["nonce"], POLICY_VERSION, "PENDING", _sign(self.key, f), now))
            self.db.audit("approval_requested", "agent", {"id": f["id"], "action": action, "target": target}, c)
        return f["id"]

    def decide(self, approval_id, approve, actor):
        if actor != "founder":
            raise PolicyDenied("only the founder can approve or deny")
        new = "APPROVED" if approve else "DENIED"
        with self.db.tx() as c:
            r = c.execute("UPDATE approval SET status=?, decided_at=? WHERE id=? AND status='PENDING'",
                          (new, self.clock.now(), approval_id))
            if r.rowcount != 1:
                raise PolicyDenied("approval %s is not pending" % approval_id)
            if not approve:
                row = c.execute("SELECT task_id FROM approval WHERE id=?", (approval_id,)).fetchone()
                c.execute("UPDATE task SET status='BLOCKED', error_code='APPROVAL_DENIED' WHERE id=? "
                          "AND status='WAITING_APPROVAL'", (row["task_id"],))
            self.db.audit("approval_" + new.lower(), actor, {"id": approval_id}, c)

    def latest(self, task_id, action):
        return self.db.conn().execute(
            "SELECT * FROM approval WHERE task_id=? AND action=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (task_id, action)).fetchone()

    def consume(self, conn, approval_id, action, target, content_digest, artifact_sha256):
        """Call inside a db.tx(). Returns (ok, reason). Single use, tamper and change detecting."""
        row = conn.execute("SELECT * FROM approval WHERE id=?", (approval_id,)).fetchone()
        if row is None:
            return False, "approval not found"
        if not hmac.compare_digest(_sign(self.key, dict(row)), row["sig"]):
            self.db.audit("approval_tamper_detected", "policy", {"id": approval_id}, conn)
            return False, "approval signature invalid (tampered)"
        if row["status"] == "CONSUMED":
            self.db.audit("approval_replay_denied", "policy", {"id": approval_id}, conn)
            return False, "approval already consumed (replay denied)"
        if row["status"] != "APPROVED":
            return False, "approval status is %s" % row["status"]
        if row["expires_at"] <= self.clock.now():
            conn.execute("UPDATE approval SET status='EXPIRED' WHERE id=?", (approval_id,))
            return False, "approval expired"
        if (row["action"], row["target"], row["content_digest"], row["artifact_sha256"]) != \
                (action, target, content_digest, artifact_sha256):
            conn.execute("UPDATE approval SET status='INVALIDATED' WHERE id=?", (approval_id,))
            self.db.audit("approval_invalidated", "policy", {"id": approval_id}, conn)
            return False, "content changed since approval (invalidated)"
        r = conn.execute("UPDATE approval SET status='CONSUMED', decided_at=? WHERE id=? AND status='APPROVED'",
                         (self.clock.now(), approval_id))
        if r.rowcount != 1:
            return False, "approval already consumed (replay denied)"
        self.db.audit("approval_consumed", "policy", {"id": approval_id}, conn)
        return True, "ok"
