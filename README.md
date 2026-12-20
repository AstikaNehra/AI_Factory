# AI Startup Factory: LOCAL_MOCK (v0.2.0-mock, milestones M1-M5)

Local, offline, zero-cost, synthetic. Nothing is deployed, published or connected. Python 3.11 standard library only.
Every external provider (hosting, Play, social, analytics) is a MOCK; metrics and feedback are SYNTHETIC fixtures.

## Run  (F() { python3 -W ignore -m factory --workspace "$PWD/workspace" "$@"; })
    F init --mode LOCAL_MOCK --attest   # YOU attest the machine is allowed (check employer policy)
    F dry-run | run | work | status | report | test
    F approvals ; F approve <id> | F deny <id>        # founder decisions are yours alone
    F manual-done <task_id>                           # after you do a manual setup step (e.g. first Play upload is manual)
    F serve                                           # dashboard on 127.0.0.1:8787, token in workspace/.dashboard_token
    F maintenance | bugfix-drill | portfolio | backup | pause | resume | kill | reconcile <task_id>

## Milestones
M1 engine + dashboard + quota ledger + backup/restore check. M2 research pipeline (20 synthetic pains, 3 clusters, evidence gate).
M3 two products (expense tracker, invoice checklist), static website generator, Flutter scaffold (UNVERIFIED), release bundle.
M4 captioned 1080x1920 video (Swift/AVFoundation, silent), store pack, mock Play state machine, social drafts and mock scheduling.
M5 metrics (retention/DAU/crash-free with explicit denominators, unknown stays null), feedback triage, seeded bug-fix drill, portfolio decision, maintenance preemption.

## Deviations (see docs/ADR_AND_THREATS.md)
SQLite not PostgreSQL; stdlib http not FastAPI; Python static generator not Astro; plain HTML/JS products tested via JavaScriptCore;
Flutter code generated but never compiled; no FFmpeg/TTS; MockModel not an LLM; dashboard process has no netguard (loopback only).
