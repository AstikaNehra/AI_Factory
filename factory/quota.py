from .errors import PolicyDenied

STALE_AFTER = 24 * 3600


class Quota:
    """Quota ledger: fails closed on unknown, stale or exhausted allowances."""

    def __init__(self, db, clock):
        self.db, self.clock = db, clock

    def report(self, provider, allowance):
        with self.db.tx() as c:
            c.execute("INSERT INTO provider_quota(provider,allowance,used,reported_at) VALUES (?,?,0,?) "
                      "ON CONFLICT(provider) DO UPDATE SET allowance=excluded.allowance, reported_at=excluded.reported_at",
                      (provider, allowance, self.clock.now()))

    def reserve(self, provider, units=1):
        with self.db.tx() as c:
            r = c.execute("SELECT * FROM provider_quota WHERE provider=?", (provider,)).fetchone()
            if r is None or r["allowance"] is None:
                raise PolicyDenied("quota unknown for %s: failing closed" % provider)
            if self.clock.now() - r["reported_at"] > STALE_AFTER:
                raise PolicyDenied("quota for %s is stale: failing closed" % provider)
            if r["used"] + units > r["allowance"]:
                raise PolicyDenied("quota exhausted for %s" % provider)
            c.execute("UPDATE provider_quota SET used=used+? WHERE provider=?", (units, provider))

    def snapshot(self):
        return [dict(r) for r in self.db.conn().execute("SELECT * FROM provider_quota")]
