from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
ANCHOR = datetime(2026, 1, 1, 4, 0, tzinfo=IST).timestamp()


def slot_index(now, interval_hours=48):
    return int((now - ANCHOR) // (interval_hours * 3600))


def trigger_cycle(ctx, now=None):
    """Create (or return) the cycle for the current slot. Idempotent; coalesces missed slots."""
    ctx.policy.check_write("trigger cycle")
    now = ctx.clock.now() if now is None else now
    slot = slot_index(now, ctx.cfg.cycle_interval_hours)
    key = "cycle-%d" % slot
    with ctx.db.tx() as c:
        existing = c.execute("SELECT * FROM cycle WHERE cycle_key=?", (key,)).fetchone()
        if existing:
            return dict(existing), False, "duplicate_key"
        active = c.execute("SELECT * FROM cycle WHERE status='ACTIVE'").fetchone()
        if active:
            return dict(active), False, "active_cycle_exists"
        last = c.execute("SELECT MAX(slot) AS s FROM cycle").fetchone()["s"]
        missed = max(0, slot - last - 1) if last is not None else 0
        cur = c.execute("INSERT INTO cycle(cycle_key,slot,status,label,coalesced_missed,created_at) "
                        "VALUES (?,?,?,?,?,?)", (key, slot, "ACTIVE", "MOCK", missed, now))
        cid = cur.lastrowid
        ctx.engine.create_tasks(c, cid, key)
        ctx.db.audit("cycle_created", "scheduler", {"key": key, "coalesced_missed": missed}, c)
        return dict(c.execute("SELECT * FROM cycle WHERE id=?", (cid,)).fetchone()), True, "created"
