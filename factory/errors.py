class PolicyDenied(Exception):
    """A policy gate refused the action. Never retried."""

class UnknownOutcome(Exception):
    """An external write may or may not have happened. Reconcile before retry."""

class GateNotRun(Exception):
    """A mandatory check could not run. Counts as NOT_RUN, never as pass."""

class TransientError(Exception):
    """Safe-to-retry failure (nothing was applied)."""

class WaitingApproval(Exception):
    """Task needs a founder approval before it can continue."""

class NeedsHumanReview(Exception):
    """Model output stayed invalid after one bounded repair."""

class ManualSetupRequired(Exception):
    """A step only the founder can do (account, console action). Parks the task; never a failure."""
