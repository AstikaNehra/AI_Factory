import hashlib
import json

from .errors import PolicyDenied, TransientError


class MockHosting:
    """Fake static-hosting provider. Never touches a network. All receipts are labeled MOCK."""
    name = "mock-hosting"

    def __init__(self, db, mode="ok"):
        self.db, self.mode = db, mode

    def deploy(self, idem_key, digest, target):
        if self.mode == "fail_before_apply":
            raise TransientError("simulated transient failure before apply")
        c = self.db.conn()
        row = c.execute("SELECT receipt FROM mock_provider_deploy WHERE idem_key=?", (idem_key,)).fetchone()
        if row:  # provider-side idempotency
            return json.loads(row["receipt"])
        receipt = {"mock": True, "provider": self.name, "deployment_id": "mock-" + hashlib.sha256(idem_key.encode()).hexdigest()[:10],
                   "url": "mock://%s/%s" % (target, digest[:8]), "publicly_deployed": False}
        c.execute("INSERT INTO mock_provider_deploy VALUES (?,?)", (idem_key, json.dumps(receipt)))
        if self.mode == "timeout_after_apply":
            raise TimeoutError("simulated timeout after the provider applied the change")
        return receipt

    def reconcile(self, idem_key):
        row = self.db.conn().execute("SELECT receipt FROM mock_provider_deploy WHERE idem_key=?", (idem_key,)).fetchone()
        return json.loads(row["receipt"]) if row else None

    def count(self):
        return self.db.conn().execute("SELECT COUNT(*) AS n FROM mock_provider_deploy").fetchone()["n"]


PLAY_FLOW = {"DRAFT": ["UPLOADED"], "UPLOADED": ["SUBMITTED", "DRAFT"], "SUBMITTED": ["IN_REVIEW"],
             "IN_REVIEW": ["LIVE", "REJECTED"], "REJECTED": ["DRAFT"], "LIVE": []}


class MockPlay:
    """Fake app-store release track. Distinct states; SUBMITTED is never LIVE; the store (not the factory) moves IN_REVIEW/LIVE."""
    name = "mock-play"

    def __init__(self, ctx):
        self.ctx = ctx

    def state(self, product_id, version):
        r = self.ctx.db.conn().execute("SELECT state FROM release WHERE product_id=? AND version=? AND channel='play'", (product_id, version)).fetchone()
        return r["state"] if r else None

    def transition(self, product_id, version, to, manifest_sha="n/a"):
        cur = self.state(product_id, version)
        if cur is None:
            if to != "DRAFT":
                raise PolicyDenied("release does not exist; first state must be DRAFT")
            with self.ctx.db.tx() as c:
                c.execute("INSERT INTO release(product_id,version,manifest_sha,channel,state,mock,created_at) VALUES (?,?,?,?,?,1,?)",
                          (product_id, version, manifest_sha, "play", "DRAFT", self.ctx.clock.now()))
                self.ctx.db.audit("play_state", "mock-play", {"product": product_id, "to": "DRAFT"}, c)
            return "DRAFT"
        if to not in PLAY_FLOW[cur]:
            raise PolicyDenied("illegal release transition %s -> %s" % (cur, to))
        with self.ctx.db.tx() as c:
            c.execute("UPDATE release SET state=? WHERE product_id=? AND version=? AND channel='play'", (to, product_id, version))
            self.ctx.db.audit("play_state", "mock-play", {"product": product_id, "from": cur, "to": to}, c)
        return to


class MockSocial:
    """Fake social scheduler: duplicate protection by (product, channel, content digest); scopes must be present; cancel before due."""
    name = "mock-social"

    def __init__(self, db):
        self.db = db

    def schedule(self, product_id, channel, content_digest, scheduled_for, idem_key, now):
        c = self.db.conn()
        dup = c.execute("SELECT * FROM social_post WHERE product_id=? AND channel=? AND content_digest=? AND status!='CANCELLED'",
                        (product_id, channel, content_digest)).fetchone()
        if dup:
            return {"mock": True, "provider_id": dup["provider_id"], "duplicate_suppressed": True, "status": dup["status"]}
        pid = "mock-post-" + hashlib.sha256(idem_key.encode()).hexdigest()[:10]
        c.execute("INSERT INTO social_post(product_id,channel,idem_key,content_digest,status,provider_id,scheduled_for,mock,created_at) VALUES (?,?,?,?,?,?,?,1,?)",
                  (product_id, channel, idem_key, content_digest, "SCHEDULED", pid, scheduled_for, now))
        return {"mock": True, "provider_id": pid, "duplicate_suppressed": False, "status": "SCHEDULED", "published": False}

    def cancel(self, provider_id, now):
        c = self.db.conn()
        r = c.execute("SELECT * FROM social_post WHERE provider_id=?", (provider_id,)).fetchone()
        if r is None or r["status"] != "SCHEDULED":
            raise PolicyDenied("only a SCHEDULED post can be cancelled")
        if float(r["scheduled_for"]) <= now:
            raise PolicyDenied("post is already due; cannot cancel")
        c.execute("UPDATE social_post SET status='CANCELLED' WHERE provider_id=?", (provider_id,))
        return True

    def reconcile(self, idem_key):
        r = self.db.conn().execute("SELECT * FROM social_post WHERE idem_key=?", (idem_key,)).fetchone()
        return {"mock": True, "provider_id": r["provider_id"], "status": r["status"]} if r else None
