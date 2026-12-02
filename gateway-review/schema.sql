CREATE TABLE IF NOT EXISTS command_inbox (
  event_id TEXT PRIMARY KEY,
  channel TEXT NOT NULL,
  thread_ts TEXT NOT NULL,
  command TEXT NOT NULL,
  received_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  receipt_state TEXT NOT NULL CHECK(receipt_state IN ('pending','sending','sent','uncertain')),
  reply_ts TEXT,
  UNIQUE(channel, thread_ts)
);
CREATE INDEX IF NOT EXISTS inbox_received ON command_inbox(received_at);
CREATE INDEX IF NOT EXISTS inbox_receipt ON command_inbox(receipt_state, received_at);

-- Single explicitly authorised synthetic provider attempt, in the existing D1.
CREATE TABLE IF NOT EXISTS workers_ai_pilot (
  slot INTEGER PRIMARY KEY CHECK(slot=1),
  event_id TEXT NOT NULL UNIQUE REFERENCES command_inbox(event_id),
  state TEXT NOT NULL CHECK(state IN ('claimed','ready','publishing','posted','blocked','uncertain')),
  updated_at INTEGER NOT NULL,
  reply_ts TEXT
);

-- Durable stop control, disabled on first creation; never reset the attempt row.
CREATE TABLE IF NOT EXISTS workers_ai_control (
  slot INTEGER PRIMARY KEY CHECK(slot=1),
  enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1))
);
INSERT OR IGNORE INTO workers_ai_control(slot,enabled) VALUES(1,0);
