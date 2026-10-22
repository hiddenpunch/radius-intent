PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO schema_version VALUES (1);
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, endpoint TEXT NOT NULL, request_json TEXT NOT NULL,
  retrieved_at TEXT NOT NULL, sha256 TEXT NOT NULL, body_path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, config_json TEXT NOT NULL, status TEXT NOT NULL,
  summary_json TEXT
);
CREATE TABLE IF NOT EXISTS blocks(
  chain_id INTEGER NOT NULL, number INTEGER NOT NULL, hash TEXT NOT NULL,
  timestamp INTEGER NOT NULL, source_id TEXT NOT NULL REFERENCES sources(id),
  PRIMARY KEY(chain_id,number)
);
CREATE TABLE IF NOT EXISTS transactions(
  chain_id INTEGER NOT NULL, hash TEXT NOT NULL, block_number INTEGER NOT NULL,
  block_hash TEXT NOT NULL, tx_index INTEGER NOT NULL,
  sender TEXT NOT NULL, recipient TEXT, value_raw TEXT NOT NULL,
  status INTEGER CHECK(status IN (0,1)), gas_used TEXT, gas_price_raw TEXT,
  l1_fee_raw TEXT, source_id TEXT NOT NULL REFERENCES sources(id),
  receipt_source_id TEXT REFERENCES sources(id),
  PRIMARY KEY(chain_id,hash)
);
CREATE TABLE IF NOT EXISTS logs(
  chain_id INTEGER NOT NULL, tx_hash TEXT NOT NULL, log_index INTEGER NOT NULL,
  block_number INTEGER NOT NULL, block_hash TEXT NOT NULL,
  emitter TEXT NOT NULL, topics_json TEXT NOT NULL, data TEXT NOT NULL,
  source_id TEXT NOT NULL REFERENCES sources(id),
  PRIMARY KEY(chain_id,tx_hash,log_index)
);
CREATE TABLE IF NOT EXISTS pool_metadata(
  chain_id INTEGER NOT NULL, address TEXT NOT NULL, at_block INTEGER NOT NULL,
  token0 TEXT NOT NULL, token1 TEXT NOT NULL, source_ids_json TEXT NOT NULL,
  identity_status TEXT NOT NULL DEFAULT 'interface_only_not_factory_verified',
  PRIMARY KEY(chain_id,address,at_block)
);
CREATE TABLE IF NOT EXISTS swaps(
  chain_id INTEGER NOT NULL, tx_hash TEXT NOT NULL, log_index INTEGER NOT NULL,
  pool TEXT NOT NULL, event_family TEXT NOT NULL,
  token_in TEXT NOT NULL, token_out TEXT NOT NULL,
  amount_in_raw TEXT NOT NULL, amount_out_raw TEXT NOT NULL,
  PRIMARY KEY(chain_id,tx_hash,log_index),
  FOREIGN KEY(chain_id,tx_hash,log_index) REFERENCES logs(chain_id,tx_hash,log_index)
);
CREATE TABLE IF NOT EXISTS token_transfers(
  chain_id INTEGER NOT NULL, tx_hash TEXT NOT NULL, log_index INTEGER NOT NULL,
  token TEXT NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL,
  amount_raw TEXT NOT NULL,
  PRIMARY KEY(chain_id,tx_hash,log_index),
  FOREIGN KEY(chain_id,tx_hash,log_index) REFERENCES logs(chain_id,tx_hash,log_index)
);
CREATE TABLE IF NOT EXISTS cases(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, chain_id INTEGER NOT NULL,
  address TEXT NOT NULL, anchor_tx TEXT NOT NULL,
  grouping_proxy TEXT NOT NULL, evidence_json TEXT NOT NULL,
  missing_evidence_json TEXT NOT NULL, detector_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_cases(
  run_id TEXT NOT NULL REFERENCES runs(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  PRIMARY KEY(run_id,case_id)
);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id),
  label TEXT NOT NULL CHECK(label IN ('positive','negative','unknown')),
  reviewer TEXT NOT NULL CHECK(length(trim(reviewer)) > 0),
  reviewed_at TEXT NOT NULL, reason TEXT NOT NULL CHECK(length(trim(reason)) > 0),
  evidence_json TEXT NOT NULL, criteria_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS legacy_events(
  address TEXT NOT NULL, tx_hash TEXT NOT NULL, event_json TEXT NOT NULL,
  source_file TEXT NOT NULL, source_sha256 TEXT NOT NULL,
  quality TEXT NOT NULL DEFAULT 'legacy_rounded_tokens_missing_contracts_and_counterparties',
  PRIMARY KEY(address,tx_hash)
);
CREATE TABLE IF NOT EXISTS legacy_claims(
  address TEXT NOT NULL, source_file TEXT NOT NULL, claim_json TEXT NOT NULL,
  source_sha256 TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'unreviewed',
  PRIMARY KEY(address,source_file)
);
CREATE INDEX IF NOT EXISTS tx_sender ON transactions(chain_id,sender,block_number);
CREATE INDEX IF NOT EXISTS log_emitter ON logs(chain_id,emitter,block_number);
CREATE VIEW IF NOT EXISTS review_queue AS
SELECT c.*, COALESCE(r.label,'unknown') AS label,
       CASE WHEN r.id IS NULL THEN 'unreviewed' ELSE 'reviewed' END AS review_status,
       r.reviewer, r.reason
FROM cases c LEFT JOIN reviews r ON r.id=(
  SELECT MAX(id) FROM reviews WHERE case_id=c.id
);
CREATE VIEW IF NOT EXISTS evaluated_cases AS
SELECT * FROM review_queue WHERE review_status='reviewed' AND label IN ('positive','negative');

CREATE TABLE IF NOT EXISTS case_assessments(
  case_id TEXT NOT NULL REFERENCES cases(id),
  version TEXT NOT NULL, assessed_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('evidence_supported','contradicted','additional_data_needed')),
  report_json TEXT NOT NULL,
  PRIMARY KEY(case_id,version)
);
CREATE VIEW IF NOT EXISTS case_progress AS
SELECT q.*, COALESCE(a.status,'not_analyzed') AS analysis_status, a.report_json AS analysis_json
FROM review_queue q LEFT JOIN case_assessments a ON a.case_id=q.id
AND a.rowid=(SELECT MAX(rowid) FROM case_assessments WHERE case_id=q.id);

-- Pool state after state_block, i.e. the market as seen by any transaction in the next block.
-- price is the mid, quote per one base token in human units; raw state stays in sources.
-- Fees are in pips (1e-6) for buying or selling the base token, so ask = price/(1-fee).
CREATE TABLE IF NOT EXISTS price_observations(
  chain_id INTEGER NOT NULL, market TEXT NOT NULL, state_block INTEGER NOT NULL,
  state_timestamp INTEGER NOT NULL, base_token TEXT NOT NULL, quote_token TEXT NOT NULL,
  price TEXT NOT NULL, fee_buy_pips INTEGER NOT NULL, fee_sell_pips INTEGER NOT NULL,
  method TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES sources(id),
  PRIMARY KEY(chain_id,market,state_block)
);

CREATE TABLE IF NOT EXISTS unavailable_requests(
  request_key TEXT PRIMARY KEY, endpoint TEXT NOT NULL, request_json TEXT NOT NULL,
  attempted_at TEXT NOT NULL, error TEXT NOT NULL
);
