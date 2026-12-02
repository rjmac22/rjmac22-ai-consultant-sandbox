-- Offline candidate for a fresh singleton pilot database, not a migration.
-- Trusted supervisor must verify current account entitlement and observed usage,
-- then round observed usage UP to milli-neurons and reserve all remaining daily
-- allowance. No release or reset on timeout, failure, or missing receipt.
CREATE TABLE IF NOT EXISTS provider_task_approval (
 slot INTEGER PRIMARY KEY CHECK(slot=1),
 task_id TEXT NOT NULL,
 prompt_sha256 TEXT NOT NULL CHECK(length(prompt_sha256)=64),
 expires_at INTEGER NOT NULL,
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 state TEXT NOT NULL CHECK(state IN ('approved','claimed')),
 claimed_at INTEGER,
 quota_day INTEGER NOT NULL CHECK(typeof(quota_day)='integer' AND quota_day>=0),
 observed_at INTEGER NOT NULL CHECK(typeof(observed_at)='integer' AND observed_at>=0),
 used_milli INTEGER NOT NULL CHECK(typeof(used_milli)='integer' AND used_milli>=0),
 reserved_milli INTEGER NOT NULL CHECK(typeof(reserved_milli)='integer' AND reserved_milli>0),
 evidence_sha256 TEXT NOT NULL CHECK(length(evidence_sha256)=64 AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
 outcome_json TEXT,
 CHECK(outcome_json IS NULL OR (state='claimed' AND length(outcome_json)<=65536)),
 CHECK(used_milli+reserved_milli=10000000)
);
