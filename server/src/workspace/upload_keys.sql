CREATE TABLE studio.library_upload_keys (
  merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  request_key varchar(160) NOT NULL,
  request_hash char(64) NOT NULL,
  asset_ids uuid[] NOT NULL,
  PRIMARY KEY (merchant_id, request_key)
);
