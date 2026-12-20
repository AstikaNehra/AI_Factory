import json
from dataclasses import dataclass, asdict, fields

MODES = ("DESIGN_ONLY", "LOCAL_MOCK", "PERSONAL_READ", "PERSONAL_WRITE_APPROVED", "PERSONAL_AUTOMATION")


@dataclass(frozen=True)
class Config:
    """Deny-all defaults. Frozen: nothing in the process can change it after load."""
    mode: str = "DESIGN_ONLY"
    environment_attested: bool = False
    zero_cost: bool = True
    timezone: str = "Asia/Kolkata"
    cycle_interval_hours: int = 48
    max_active_builds: int = 1
    max_research_tasks: int = 2
    max_model_calls_per_task: int = 8
    max_retries: int = 2
    max_external_spend_inr: int = 0
    workspace_root: str = None
    cloud_model_opt_in: bool = False
    allow_paid_fallback: bool = False
    publish_channels: tuple = ()
    retention_days_logs: int = 30
    kill_switch: bool = False

    def validate(self):
        if self.mode not in MODES:
            raise ValueError("unknown mode %r" % self.mode)
        if not self.zero_cost or self.max_external_spend_inr != 0:
            raise ValueError("zero-cost mode requires max_external_spend_inr == 0")
        if self.allow_paid_fallback or self.cloud_model_opt_in:
            raise ValueError("paid fallback and cloud models are not permitted")
        if self.publish_channels:
            raise ValueError("publish_channels must be empty in this prototype")
        if self.mode == "LOCAL_MOCK" and not (self.workspace_root and self.environment_attested):
            raise ValueError("LOCAL_MOCK needs workspace_root and environment_attested")
        return self

    @classmethod
    def load(cls, path):
        with open(path) as f:
            raw = json.load(f)
        known = {x.name for x in fields(cls)}
        extra = set(raw) - known
        if extra:
            raise ValueError("unknown config keys: %s" % sorted(extra))
        if "publish_channels" in raw:
            raw["publish_channels"] = tuple(raw["publish_channels"])
        return cls(**raw).validate()

    def dump(self, path):
        d = asdict(self)
        d["publish_channels"] = list(self.publish_channels)
        with open(path, "w") as f:
            json.dump(d, f, indent=2)
