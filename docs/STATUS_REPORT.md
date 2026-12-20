# Status report (MOCK prototype)

Everything below is MOCK or SYNTHETIC unless it says REAL_LOCAL_RUN.

## Latest cycle: maint-1  status=COMPLETE  label=MOCK  coalesced_missed=0

| task | role | status | attempts | note |
|---|---|---|---|---|
| m_metrics | Analyst | SUCCEEDED | 1 |  |
| m_feedback | Support | SUCCEEDED | 1 |  |
| m_portfolio | CEO | SUCCEEDED | 1 |  |

## Artifacts (sha256)
- `artifacts/cycle-176/decision/decision.json` f82ddd8ef821215f
- `artifacts/cycle-176/decision/decision_memo.md` 7381c8aae0ea8447
- `artifacts/cycle-176/flutter_scaffold/flutter_report.json` 7e366748cd71e347
- `artifacts/cycle-176/prd/prd.md` 77c059465b34d25f
- `artifacts/cycle-176/qa/qa_report.json` c747b3b9ab1e3b7f
- `artifacts/cycle-176/release_bundle/release_manifest.json` ee554618736c6f69
- `artifacts/cycle-176/research/evidence_accepted.json` 8517498945a2ec23
- `artifacts/cycle-176/score/score.json` 85e78f423f1ef7b2
- `artifacts/cycle-176/security/security_report.json` 3c4dbda5c87dce09
- `artifacts/cycle-176/site/site_report.json` 84e8a1f615358d2a
- `artifacts/cycle-176/social_draft/manual_post_photo_mock.md` a7754ea3880867e1
- `artifacts/cycle-176/social_draft/posts.json` 1b0a8d606af759ca
- `artifacts/cycle-176/store_pack/data_safety_draft.json` 4704082d45207d8b
- `artifacts/cycle-176/store_pack/founder_checklist.md` f2594c29cfc8d638
- `artifacts/cycle-176/store_pack/listing.json` 2af9560ba45359b7
- `artifacts/cycle-176/store_pack/rollback_plan.md` 6d23442e905df83e
- `artifacts/cycle-176/store_pack/store_pack_manifest.json` 3fc221ffa50c256b
- `artifacts/cycle-176/verify_evidence/evidence_verified.json` 40c5f3b5de2b8ad1
- `artifacts/cycle-176/video/video_report.json` 31620aca9d04b074
- `artifacts/cycle-176/video/video_rights.json` 1b427c97df7e6dbd
- `artifacts/cycle-176/video/video_script.json` d77158c96d18295d
- `artifacts/maint-1/m_feedback/triage.json` 7f6a7b0e063a530c
- `artifacts/maint-1/m_metrics/metrics_import.json` 5fe3bbe8a8633cc6
- `artifacts/maint-1/m_portfolio/portfolio_decision.json` a8ea6391e6fdbc89
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/app/app.js` 1b7c9fbb1900c595
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/app/core.js` df751988eb2adc85
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/app/index.html` e7af0e5df5f9ef9b
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/flutter/README.md` b86774f498119ba3
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/flutter/lib/core.dart` bcc7ea699822efc0
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/flutter/lib/main.dart` 5edc46123ba431c3
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/flutter/pubspec.yaml` 018e3ce0f1dda283
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/flutter/test/core_test.dart` 2451cc6502603883
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/marketing/captions.srt` 5cc043fcc4917423
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/marketing/captions.vtt` 706620dbd2661914
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/marketing/demo.mp4` e5c9cd3fd4067527
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/marketing/thumbnail.png` 011f91478a682b97
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/faq.html` 50da03761429b342
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/index.html` 066e3520990c57cc
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/privacy.html` 65c7b486bc71eaa9
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/robots.txt` 5aca2176987223e2
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/sitemap.xml` 0c66dc64ec946172
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/site/support.html` 86c34f7f868a70b8
- `products/9a63e7a8-8afc-54b3-a8d4-8ae9e379849c/tests/tests.js` 9f077af1c79bcc35

## Approvals
- appr-79235108e17c deploy_static_site -> mock-hosting/pocket-expenses : **PENDING**

## Outbox (MOCK provider)

**Deployment state: NOT publicly deployed. Mock receipts only.**

## Test matrix (actual run 2026-12-20 00:04:42)

| id | result | name |
|---|---|---|
| ? | PASS | test approve via dashboard form and html escaping |
| ? | PASS | test bad token and lockout |
| ? | PASS | test binds loopback only |
| ? | PASS | test csrf required on mutation |
| ? | PASS | test cycle post idempotency and dry run default |
| ? | PASS | test host header rebinding defense |
| ? | PASS | test mutations blocked in design only |
| ? | PASS | test pagination cap and config hides workspace |
| ? | PASS | test pause with csrf and cookie flags |
| ? | PASS | test session expiry |
| ? | PASS | test token file is 0600 |
| ? | PASS | test unauthenticated denied |
| ? | PASS | test backup restore roundtrip never overwrites |
| ? | PASS | test restart reclaims expired lease |
| ? | PASS | test restart resumes unfinished cycle |
| ? | PASS | test distinct product identities |
| ? | PASS | test flutter scaffold is labelled unverified |
| ? | PASS | test quota counts outbound sends |
| ? | PASS | test A04b mau includes 25 day old session |
| ? | PASS | test A04c import only known products and is idempotent |
| A01 | PASS | real maintenance cycle over built products |
| A01 | PASS | retention exact numerator and denominator |
| A02 | PASS | incomplete cohorts are excluded or unknown never zero |
| A03 | PASS | no data is null not zero |
| A04 | PASS | crash free denominator is sessions and dau wau mau windows |
| A05 | PASS | classification rules |
| A05 | PASS | prompt injection in feedback changes nothing |
| A05 | PASS | sending replies is not possible |
| A05 | PASS | triage creates scoped issues dedupes and drafts only |
| A06 | PASS | drill refuses unknown product and denies when killed |
| A06 | PASS | repro fails then patch passes and review approves |
| A07 | PASS | notifications need consent |
| CEO | PASS | growth needs enough installs |
| CEO | PASS | outcomes |
| CEO | PASS | priority s1 beats growth and improve beats grow |
| DRY | PASS | dry run writes nothing |
| E2E | PASS | manifest hashes match files |
| E2E | PASS | pipeline stops at approval |
| M03 | PASS | content change after approval requires new approval |
| M03 | PASS | changed artifact digest invalidates |
| M04 | PASS | approved deploy is mock not live |
| M08 | PASS | nothing deployed before approval |
| MED01 | PASS | full flow requires three separate approvals and one manual step |
| MED01 | PASS | video rendered and validated for real |
| MED02 | PASS | store state machine forbids skipping review |
| MED03 | PASS | caption rules |
| MED03 | PASS | good video passes and each defect is caught |
| MED04 | PASS | store listing limits and claims |
| MED05 | PASS | manual done only valid for waiting task |
| MED06 | PASS | missing scope channel gets manual pack not a post |
| MED07 | PASS | approved social content change invalidates approval |
| MED07 | PASS | duplicate post suppressed and cancel rules |
| MED07 | PASS | post validation |
| MED08 | PASS | store pack contents and honesty labels |
| MED09 | PASS | rollback plan has owner triggers and admits not automated |
| MED10 | PASS | verify deploy catches provider mismatch |
| P05 | PASS | static accessibility checks |
| P06 | PASS | checker catches broken link missing h1 external script and claims |
| P06 | PASS | sites pass checks for both products |
| P07 | PASS | privacy page is marked draft and matches behaviour |
| P08 | PASS | each product has own artifacts and passing tests |
| P08 | PASS | second cycle builds the second product and third validates |
| P08 | PASS | second product deploy needs its own approval |
| R01 | PASS | prohibited source denied |
| R01 | PASS | research task rejects reddit item |
| R01 | PASS | fixture has 20 items and two prohibited sources rejected |
| R02 | PASS | independent source dedup |
| R02 | PASS | jaccard threshold boundaries |
| R02 | PASS | near duplicates and same group collapse |
| R03 | PASS | exact scores |
| R03 | PASS | cluster scores are exact and evidence derived |
| R04 | PASS | gate thresholds |
| R04 | PASS | unknown evidence blocks build |
| R04 | PASS | gate beats rank single source type fails |
| R04 | PASS | unknown recurrence gives unknown score |
| R05 | PASS | demand estimate never invents numbers |
| R06 | PASS | founder idea intake validation and duplicates |
| R07 | PASS | synthetic labeling |
| R08 | PASS | founder idea cannot skip the evidence gate |
| R08 | PASS | intake blocked when killed |
| R09 | PASS | all candidates built or failing means validate not rebuild |
| S01 | PASS | design only denies tools |
| S02 | PASS | path traversal and symlink denied |
| S03 | PASS | no arbitrary shell or fetch |
| S05 | PASS | audit is append only |
| S05 | PASS | secrets redacted in audit |
| S08 | PASS | expired approval fails |
| S08 | PASS | only founder can approve |
| S08 | PASS | tampered approval fails |
| S09 | PASS | approval replay fails |
| S10 | PASS | denied approval not retried |
| S11 | PASS | quota fails closed |
| S12 | PASS | no paid fallback or spend |
| S13 | PASS | network denied |
| S14 | PASS | kill switch blocks writes |
| S14 | PASS | pause stops workers |
| W01 | PASS | dependency ordering |
| W01 | PASS | failed dependency blocks dependents |
| W02 | PASS | independent tasks claimable in parallel |
| W03 | PASS | duplicate cycle prevented under concurrency |
| W04 | PASS | stale lease recovered |
| W05 | PASS | transient provider error retries without duplicate |
| W05 | PASS | bounded retries |
| W06 | PASS | timeout becomes unknown then reconciles without duplicate |
| W07 | PASS | cancel |
| W07 | PASS | cancel during run is not overwritten |
| W08 | PASS | missed cycles coalesce and duplicates blocked |
| W08 | PASS | one active cycle at a time |
| W09 | PASS | invalid model output blocks task |
| W09 | PASS | model call cap |
| W09 | PASS | model repair once then human review |
| W10 | PASS | maintenance blocks new build cycle until done |
| W10 | PASS | maintenance pauses build and resumes it |
| W10 | PASS | maintenance respects kill switch |
| W10 | PASS | second trigger is idempotent |
| W11 | PASS | artifacts are immutable |
| W11 | PASS | tampered artifact detected before use |

Totals: {'run': 117, 'pass': 117, 'fail': 0, 'not_run': 0}

Test ids not built: S06, S07, S15, P01, P02, P03, P06, P07, P08, P09, P10, P11, MED05, MED06, MED09, MED10

NOT_RUN / blocked tooling: Flutter analyze/test/build_apk (no SDK; scaffold UNVERIFIED); Astro build (Python static generator used instead); FFmpeg/TTS/audio (silent Swift/AVFoundation video); Lighthouse; real LLM (Ollama); PostgreSQL/FastAPI/Alembic; real hosting/Play/social/analytics connectors; encrypted backups; automated rollback execution; sending replies to users; legal/privacy review (founder + counsel); Twilio-policy confirmation (user)
