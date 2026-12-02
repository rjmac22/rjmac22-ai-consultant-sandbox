-- Dedicated provider approval record, not a queue. Provision only via trusted
-- administrative admission after independent entitlement and workload checks.
CREATE TABLE IF NOT EXISTS provider_task_approval (
 slot INTEGER PRIMARY KEY CHECK(slot=1),
 task_id TEXT NOT NULL,
 prompt_sha256 TEXT NOT NULL CHECK(length(prompt_sha256)=64),
 expires_at INTEGER NOT NULL,
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 state TEXT NOT NULL CHECK(state IN ('approved','claimed')),
 claimed_at INTEGER
);
