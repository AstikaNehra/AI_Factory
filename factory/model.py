from .errors import NeedsHumanReview, PolicyDenied


def validate(schema, obj):
    """schema: {field: (type_name, lo, hi)}; type_name 'int?' allows null."""
    errs = []
    if not isinstance(obj, dict):
        return ["output is not an object"]
    for k, (tn, lo, hi) in schema.items():
        if k not in obj:
            errs.append("missing " + k)
            continue
        v = obj[k]
        if v is None and tn.endswith("?"):
            continue
        if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
            errs.append("%s must be int in [%d,%d]" % (k, lo, hi))
    return errs


class MockModel:
    """Deterministic stand-in for a local model. NOT a real LLM. Label: MOCK."""
    label = "MOCK"

    def __init__(self, max_calls, glitch_first=False, always_invalid=False):
        self.max_calls, self.glitch_first, self.always_invalid = max_calls, glitch_first, always_invalid
        self.calls = 0
        self.repairs = 0

    def begin_task(self):
        self.calls = 0

    def _call(self, kind, inp):
        self.calls += 1
        if self.calls > self.max_calls:
            raise PolicyDenied("model call cap exceeded")
        if self.always_invalid or (self.glitch_first and kind == "first"):
            return {"pain": "high"}
        return dict(inp["hints"])

    def generate_structured(self, schema, inp, max_tokens=512):
        out = self._call("first", inp)
        if not validate(schema, out):
            return out
        self.repairs += 1  # exactly one bounded repair
        out = self._call("repair", inp)
        if not validate(schema, out):
            return out
        raise NeedsHumanReview("model output invalid after one repair")
