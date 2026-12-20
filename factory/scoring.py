WEIGHTS_VERSION = "w1"
# Integer form of 25*p/5 + 20*t/5 + 20*r/5 + 15*u/5 + 10*g/5 + 10*v/5 (exact, no floats).
MULT = {"pain": 5, "time_or_money_saved": 4, "reachable_user_base": 4,
        "repeat_use": 3, "market_gap": 2, "revenue_potential": 2}
SCHEMA = {k: ("int?", 0, 5) for k in MULT}


def weighted(components):
    """Return (score, missing). Any unknown (None/absent) component yields score None."""
    missing = [k for k in MULT if components.get(k) is None]
    if missing:
        return None, missing
    return sum(MULT[k] * components[k] for k in MULT), []


def gate(score, feasibility, independent, source_types, segment, measurable_benefit):
    reasons = []
    if score is None:
        reasons.append("score unknown")
    elif score < 75:
        reasons.append("score %s < 75" % score)
    if feasibility is None or feasibility < 3:
        reasons.append("feasibility < 3")
    if independent < 3:
        reasons.append("fewer than 3 independent evidence items")
    if source_types < 2:
        reasons.append("fewer than 2 source types")
    if not segment:
        reasons.append("no named segment")
    if not measurable_benefit:
        reasons.append("no measurable benefit")
    return (not reasons), reasons
