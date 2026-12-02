# 8ET — operating standard for the next 12 months

Last reviewed: 2026-12-02. This document distinguishes **deployed controls** from **unimplemented changes**.

## Priority and data contracts

1. **User-facing service**: 8et.ru homepage, /statistics, /results and /api/site-feed?paged=1 must work without sign-in. Home requests must fetch **no more than 24 forecast rows** at first; additional rows load only on demand.
2. **Published predictions**: retain the original selection, market scope, bookmaker quote, quote time, source/event ID, publication receipt and source data. Keep LINE_OBSERVATION separate from independently model-generated MODEL_PICK.
3. **Results**: process confirmed final results every 30 minutes where providers allow; retry older OPEN events until authoritative settlement is available. Never invent outcomes or force WIN/LOSS after six hours without evidence. Distinguish regulation, overtime, shootouts, spreads, totals and voids.
4. **Storage**: Google Sheets is the small hot index and ledger, NOT the unbounded raw quote archive. Store every historical published prediction and result, do not delete losses or retroactively inflate performance. Audit full ROI separately from retrospectively filtered sample ROI.

## Currently deployed (verified 2026-12-02)

- GitHub Actions `.github/workflows/8et-watchdog.yml` runs read-only public endpoint checks every 15 minutes, plus manual dispatch. The Python script checks the seven main routes, JSON page size <= 24, live source, 15-minute feed snapshot age, and provides a deduplicated GitHub issue for failures. Its first push-triggered run succeeded. GitHub schedules are not hard real-time.
- `.github/workflows/reachability-residential.yml` performs daily remote probes including Russian consumer-network measurements, but network-probe availability and representativeness are not guaranteed.
- A separate daily ChatGPT automation audits Vercel logs, the Google Sheets 20-million-cell ceiling, the raw quote gap, new publications and open settlements. Changes are allowed only after a verified backup and exact bounds; no automatic deletion of populated quote history.
- 8et.ru, /statistics, /results and the 24-item feed returned HTTP 200 on 2026-12-02.
- The raw quote sheet had an enormous blank internal gap despite valid later rows. It was removed, leaving approximately 6.66m allocated cells in the working spreadsheet with a separate full backup.
- The 8et.ru/results standalone production page now fetches 24-row paged JSON and a small summary rather than the >1MB complete feed; its client retains last successfully loaded results during temporary upstream failures. Production HTML and /api/site-feed?paged=1 both verified HTTP 200 on 2026-12-02.
- A further 62,999 raw quote rows older than ~48h were verified by reading EVERY timestamp in the targeted range and then archived by copying the full workbook (backup ID 1i6NGvNGFRjvkdu2Q67WqpM7bTkTfB1gd23v0qtAz6UQ). The primary sheet was trimmed to 61,471 rows and 5,220,861 allocated cells immediately after mutation; betting results and full ledger counts remained unchanged.
- An additional hourly ChatGPT automation performs a conservative quota/storage guard, only modifying aged raw quote rows after full independent backup and exact validation. This is supplementary resilience, not equivalent to changing the writer source.
- ops/8et_archive_guard.gs has been committed with a published-only raw quote gate, 80% hard storage pause, 48h verified Drive gzip archive batches, manifest checksums, readback and source recheck. This module is NOT installed in the active Apps Script project; it is guarded by ops/test_archive_guard.cjs and a separate GitHub Actions syntax/behavior test.

## Critical work STILL NOT deployed — primary Apps Script ownership required

The production 8ET 9.2.42 Apps Script `Code.gs` must be edited in the Apps Script project, which is not managed by the GitHub `8et-feed` repository. A backup document is NOT proof that the live source was updated.

**Pending rollout:** open the live script via an authenticated Apps Script editor, make a revision backup, add the tested ops/8et_archive_guard.gs file, run e8etArchiveGuardDryRun_() once, then connect e8etQuoteShouldPersist_() ONLY around RAW observation writes and call e8etArchiveGuardTick_() at the end of the EXISTING central tick with a runtime budget. Do not wrap site prediction/settlement writes. Test one full scan, verify Telegram message receipts and results, then monitor 24h. Do not claim deployed until live code and logs prove it.

**P0 storage producer fix**
- Audit every writer to `8ET_ЛИНИЯ_30МИН` and every computed insert index. Use a single lock/central writer; never derive append positions from stale saved grid row counts or `getMaxRows()`. Re-read authoritative last content row before every write and allocate only exactly the necessary rows.
- Write published forecasts and results first. Never block them behind raw quote archiving.
- Make the quote writer idempotent on event ID + market + selection + price timestamp or scan slot. Track rows read/written/failed and task duration, and implement hard per-tick write budgets.
- Move the bulk `FULL_LINE_SNAPSHOT` to an independent archival store (e.g. dated gzip CSV objects in Google Drive); store the last 24–48 hours only in the working table. Archive in bounded batches with a **manifest of date-range, row-count, checksum and external file IDs**, validate data before deletion, keep a retry-safe checkpoint, and never delete data that are not proved backed up.
- Near the 20m limit, stop raw quote imports but allow predictions/results to continue. Add warnings at 70%, import pause at 80% and hard cutout at 85%; reserve remaining capacity for ledger and settlements. On uncertainty, retain original data and alert instead of unsafe deletion.
- Disable heavy Fonbet full-line archival unless a measured benefit to published, verifiable forecasts is demonstrated. Fonbet may remain a source of match metadata, limited prices or as fallback. Never label imported opposing lines as independent model picks.

**P0 results**
- Make verified settlement independent of raw quote storage. Query providers in bounded parallel/date groups and by exact bookmaker event IDs. Maintain per-provider rate budgets and retry queue. Avoid duplicate settlements and only settle when correct market scope is independently known.
- Target 30-minute cycles with checkpoints. A run older than 90 minutes triggers an alert; repeated 0 settlements + increasing overdue OPEN triggers investigation, not fictional scores.

**P1 web availability**
- Current full `/api/site-feed` is >1MB and occasionally emits `8ET_LIVE_FEED_FALLBACK` timeout. Avoid using it for the homepage; use 24-row paged API. Implement a bounded server cache/stale last-known-good snapshot for failed upstream reads; explicitly mark stale age. Health response must differentiate live/upstream outage/cache fallback. Ensure summary/results use small purpose-built APIs, not repeatedly downloading the entire feed.
- Keep homepage light, serve immutable hashed CSS/JS and test the actual first 24 forecast cards on both Android and desktop. DNS is externally managed at reg.ru; test Russian access separately from the Vercel data-center check.

## Target service-level checks

| Control | Target and action |
|---|---|
| Public availability | Check each 15 min; after retries, open one incident, close after recovery |
| Russia network reachability | Daily remote comparison of cellular/residential routes |
| Feed availability | Paged endpoint HTTP 200, well-formed JSON, <=24 rows |
| Feed freshness | Backend snapshot <=15 min; alert on stale upstream |
| Prediction ingestion | Record per-cycle PICKS/published receipt; alert after 3 hours with no new publication only after confirming fixtures existed |
| Results | Try every 30 min; overdue OPEN >6h escalated, not auto-graded |
| Storage | Warn >=70%; pause raw imports at >=80%, require human/code-installed policy; protect hot ledger |
| Backups | Daily incremental archives and manifest, weekly integrity sample, monthly restore drill (after installing producer) |
| Alert response | Restore safe last-known-good pages/data; never roll back betting or settlement history |
| Credentials | Secret manager only; no tokens in repos, logs or ChatGPT messages |
| Long-term stability | Monthly inspect repository Actions scheduling, retention and hosting quotas; quarterly disaster recovery test |

## Recovery runbook

1. Check public /, /statistics, /results, /api/site-feed?paged=1 and Vercel runtime errors.
2. Read `КОНТРОЛЬ_8ET` and `E8V9_ЛОГ`. Distinguish new match availability, model selection, saved site rows and actual Telegram receipts.
3. If Sheets is near 20m: check exact `getLastRow` vs `getMaxRows`, scan only suspected blank interior range; make a dated full backup and verify boundary rows. Remove only conclusively empty rows. Do **not** delete populated history without separately verified archival copies.
4. If full feed stalls, leave the 24-first feed and static HTML online; avoid repeated uncached full-feed polling. Fix upstream data fetch/cache in source project.
5. If outcomes are missing, query exact events from verified providers, preserve sources and audit history. No synthetic results.
6. Confirm restoration on production URLs and log the before/after counts. When editing Apps Script, first deploy a testable revision and verify one complete import, publication and settlement cycle.

## Limits and failure modes over one year

- No free hosted service guarantees 100% uptime. GitHub Actions can be delayed; scheduled workflows on inactive public repos may be disabled after extended inactivity. Daily automation should verify scheduler health.
- Vercel domain DNS, upstream sports data, Google Apps Script quotas, Google Drive storage and Telegram availability are separate fault domains. One backup outside the Google spreadsheet itself is desirable.
- Disk/row growth scales with **every market quote**, not with number of published forecasts. A system that writes raw full-line snapshots without bounded retention cannot last a year within Sheets quotas.
- A year without human intervention requires tested restoration, reliable credentials/renewal, monitored quotas, owner notifications and independently verified settlements. These are engineering targets, not already-proven results.
