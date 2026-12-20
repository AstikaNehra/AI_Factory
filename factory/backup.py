import hashlib
import os
import sqlite3
import time


def backup(ctx):
    d = os.path.join(ctx.root, "backups")
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, "factory-%d.db" % int(ctx.clock.now()))
    src = ctx.db.conn()
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
    ctx.audit("backup_created", "operator", {"file": os.path.basename(dest)})
    return dest


def restore_check(backup_path, target_path):
    """Restore into a NEW file (never overwrites the live DB) and verify integrity."""
    if os.path.exists(target_path):
        raise FileExistsError("refusing to overwrite " + target_path)
    src = sqlite3.connect(backup_path)
    dst = sqlite3.connect(target_path)
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        counts = {t: dst.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                  for t in ("cycle", "task", "approval", "artifact", "audit_event", "outbox")}
    finally:
        src.close(); dst.close()
    return {"integrity_ok": ok, "counts": counts, "note": "NOT encrypted: encrypted backups need an owner-held key (not built)"}
