# ADRs and threat notes (prototype)
ADR-1 SQLite (stdlib) not PostgreSQL: Postgres is not installed and installing is out of scope. Atomic claims use BEGIN IMMEDIATE (single-writer) instead of SKIP LOCKED. Revisit at M1 proper.
ADR-2 Stdlib only, no FastAPI/Alembic/SQLAlchemy: no package installs without approval; no network allowed. CLI replaces the API and dashboard.
ADR-3 Web app (plain HTML/JS) instead of Flutter+Astro: neither toolchain is installed. JS logic tested with macOS JavaScriptCore via osascript.
ADR-4 Mock model is deterministic fixtures, not a local LLM (Ollama not installed). It exercises the schema, one-repair and human-review path only.
ADR-5 Approvals: HMAC-signed, single-use, digest-bound, expiring. The key is a 0600 file in the workspace: outside the model path by convention only, not by an OS boundary.
Threats covered by tests: path traversal and symlink escape, raw shell, egress, approval tamper/replay/expiry/content change, duplicate cycles, stale leases, retries, unknown outcomes, artifact tamper, secret redaction, kill switch.
Threats NOT covered: real sandbox/container isolation (the JS runner is a fixed-argv subprocess, not isolated), prompt injection from real sources (no real sources), SSRF/DNS rebinding (no fetcher exists), dependency confusion (no deps), dashboard auth/CSRF (no dashboard).

## Added in M1-M5
ADR-6 Dashboard: stdlib ThreadingHTTPServer on 127.0.0.1, token login, HttpOnly SameSite=Strict cookie, per-session CSRF, Host allowlist, CSP. The netguard is NOT installed in the serve process. Only actor "founder" can decide approvals.
ADR-7 Static site generator in Python replaces Astro. Flutter project is generated as text and labelled UNVERIFIED: analyze/test/build_apk NOT_RUN.
ADR-8 Video via Swift (WKWebView snapshots -> AVAssetWriter H.264). Silent: no audio track. Validated by an independent probe (size, duration, fps, blank/distinct frames, caption timeline).
ADR-9 Mock providers report synthetic quotas; unknown/stale/exhausted quotas fail closed. Mock Play cannot skip states; SUBMITTED is never LIVE. Social scheduler suppresses duplicates; cancel only while SCHEDULED.
ADR-10 Metrics: incomplete cohorts and missing data yield null, never zero. Crash-free is per SESSIONS. Feedback is untrusted data: injection/spam flagged, never acted on; replies are drafts only (sending is denied by policy).
ADR-11 Maintenance cycles pause build cycles (PAUSED_FOR_MAINTENANCE) and auto-resume them. The bug-fix drill uses a SEEDED defect, produces a 0.1.1-mock pack, and deploys nothing.
Still NOT covered: container isolation, real-source prompt injection, SSRF (no fetcher), unencrypted backups, no OS-level separation of the approval key.
