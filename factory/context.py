import hashlib
import json
import os

from .adapters import MockHosting, MockPlay, MockSocial
from .approvals import Approvals, load_key
from .clock import Clock
from .db import DB
from .errors import PolicyDenied
from .model import MockModel
from .policy import Policy
from .quota import Quota

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha256(b):
    return hashlib.sha256(b).hexdigest()


class Context:
    def __init__(self, cfg, clock=None, fixtures_dir=None, model=None, hosting_mode="ok"):
        cfg.validate()
        self.cfg = cfg
        self.clock = clock or Clock()
        self.root = os.path.realpath(cfg.workspace_root)
        os.makedirs(self.root, exist_ok=True)
        self.db = DB(os.path.join(self.root, "factory.db"), self.clock)
        self.policy = Policy(cfg, self.db)
        self.quota = Quota(self.db, self.clock)
        self.poll_mock_quotas()
        self.approvals = Approvals(self.db, self.clock, load_key(os.path.join(self.root, ".approval.key")))
        self.model = model or MockModel(cfg.max_model_calls_per_task)
        self.hosting = MockHosting(self.db, hosting_mode)
        self.play = MockPlay(self)
        self.social = MockSocial(self.db)
        self.fixtures_dir = fixtures_dir or os.path.join(PKG_ROOT, "fixtures")
        self.src_dir = os.path.join(PKG_ROOT, "product_src")
        from .engine import Engine  # late import: engine needs ctx
        self.engine = Engine(self)

    MOCK_QUOTAS = {"mock-hosting": 100, "mock-social": 100, "mock-play": 100}

    def poll_mock_quotas(self):
        """The MOCK providers 'report' a synthetic allowance, like polling a provider quota API. Unknown or stale
        quota for any other provider still fails closed (tested in S11)."""
        for name, allowance in self.MOCK_QUOTAS.items():
            self.quota.report(name, allowance)

    def audit(self, event, actor, payload=None):
        self.db.audit(event, actor, payload)

    # --- artifact store -------------------------------------------------
    def cycle_key(self, task):
        return self.db.conn().execute("SELECT cycle_key FROM cycle WHERE id=?", (task["cycle_id"],)).fetchone()[0]

    def task_rel(self, task, name):
        return "artifacts/%s/%s/%s" % (self.cycle_key(task), task["name"], name)

    def write_file(self, task, relpath, data):
        self.policy.check_write("write file")
        full = self.policy.safe_path(relpath)
        digest = sha256(data)
        row = self.db.conn().execute("SELECT sha256 FROM artifact WHERE relpath=?", (relpath,)).fetchone()
        if row:
            if row["sha256"] != digest:
                raise PolicyDenied("artifact %s is immutable and content differs" % relpath)
            return relpath
        os.makedirs(os.path.dirname(full), exist_ok=True)
        tmp = full + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, full)
        with self.db.tx() as c:
            c.execute("INSERT OR IGNORE INTO artifact(task_id,relpath,sha256,size) VALUES (?,?,?,?)",
                      (task["id"], relpath, digest, len(data)))
        return relpath

    def read_file(self, relpath):
        full = self.policy.safe_path(relpath)
        row = self.db.conn().execute("SELECT sha256 FROM artifact WHERE relpath=?", (relpath,)).fetchone()
        if row is None:
            raise PolicyDenied("no registered artifact %s" % relpath)
        with open(full, "rb") as f:
            data = f.read()
        if sha256(data) != row["sha256"]:
            raise PolicyDenied("artifact hash mismatch for %s (modified after creation)" % relpath)
        return data

    def write_json(self, task, name, obj):
        return self.write_file(task, self.task_rel(task, name), json.dumps(obj, indent=2, sort_keys=True).encode())

    def read_json(self, task, task_name, name):
        rel = "artifacts/%s/%s/%s" % (self.cycle_key(task), task_name, name)
        return json.loads(self.read_file(rel))
