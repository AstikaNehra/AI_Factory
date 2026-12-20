import json

from .errors import TransientError, UnknownOutcome


def get(ctx, key):
    return ctx.db.conn().execute("SELECT * FROM outbox WHERE idem_key=?", (key,)).fetchone()


def send(ctx, key, call, provider="mock-hosting"):
    """Send one outbox row exactly once. The DB is never held open across the external call."""
    row = get(ctx, key)
    if row["status"] == "SENT":
        return json.loads(row["receipt"])
    if row["status"] == "UNKNOWN_OUTCOME":
        raise UnknownOutcome("reconcile before any retry")
    ctx.policy.check_write("external write")
    ctx.quota.reserve(provider)
    with ctx.db.tx() as c:
        c.execute("UPDATE outbox SET attempts=attempts+1 WHERE idem_key=?", (key,))
    try:
        receipt = call()
    except TimeoutError:
        with ctx.db.tx() as c:
            c.execute("UPDATE outbox SET status='UNKNOWN_OUTCOME' WHERE idem_key=?", (key,))
            ctx.db.audit("outbox_unknown_outcome", "outbox", {"key": key}, c)
        raise UnknownOutcome("timeout: outcome unknown")
    except TransientError:
        raise
    with ctx.db.tx() as c:
        c.execute("UPDATE outbox SET status='SENT', receipt=? WHERE idem_key=?", (json.dumps(receipt), key))
        ctx.db.audit("outbox_sent", "outbox", {"key": key, "mock": True}, c)
    return receipt


def reconcile(ctx, key, adapter):
    row = get(ctx, key)
    if row is None or row["status"] != "UNKNOWN_OUTCOME":
        return row["status"] if row else None
    found = adapter.reconcile(key)
    with ctx.db.tx() as c:
        if found:
            c.execute("UPDATE outbox SET status='SENT', receipt=? WHERE idem_key=?", (json.dumps(found), key))
        else:
            c.execute("UPDATE outbox SET status='PENDING' WHERE idem_key=?", (key,))
        ctx.db.audit("outbox_reconciled", "outbox", {"key": key, "applied": bool(found)}, c)
    return "SENT" if found else "PENDING"
