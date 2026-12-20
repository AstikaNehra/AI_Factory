import os
from .errors import PolicyDenied

POLICY_VERSION = "policy-v1"


class Policy:
    """Deterministic gate. Runs outside any model. Deny by default."""

    def __init__(self, cfg, db):
        self.cfg = cfg
        self.db = db

    def kill_active(self):
        return self.cfg.kill_switch or self.db.get_control("kill") == "1"

    def paused(self):
        return self.db.get_control("paused") == "1"

    def require_tools(self):
        if self.cfg.mode == "DESIGN_ONLY":
            raise PolicyDenied("DESIGN_ONLY mode denies all tool use, file access and writes")
        if self.cfg.mode != "LOCAL_MOCK":
            raise PolicyDenied("mode %s is not implemented in this prototype" % self.cfg.mode)

    def check_write(self, what="write"):
        self.require_tools()
        if self.kill_active():
            raise PolicyDenied("kill switch active: %s blocked" % what)

    def safe_path(self, rel):
        """Resolve a workspace-relative path; refuse traversal, absolute paths, symlink escapes, dotfiles."""
        self.require_tools()
        if not isinstance(rel, str) or not rel or "\x00" in rel or os.path.isabs(rel):
            raise PolicyDenied("path must be a non-empty relative path")
        if any(part.startswith(".") for part in rel.replace("\\", "/").split("/") if part not in ("",)):
            raise PolicyDenied("hidden or parent-relative path components are denied")
        root = os.path.realpath(self.cfg.workspace_root)
        full = os.path.realpath(os.path.join(root, rel))
        if os.path.commonpath([root, full]) != root:
            raise PolicyDenied("path escapes workspace root")
        return full

    def run_shell(self, *_a, **_k):
        raise PolicyDenied("raw shell commands are never permitted; use an allowlisted fixed runner")

    def fetch(self, url):
        raise PolicyDenied("network egress is denied in LOCAL_MOCK")
