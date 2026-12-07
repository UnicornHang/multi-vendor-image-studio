CREATE TABLE studio.product_canvases (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL,
  product_id uuid NOT NULL UNIQUE,
  schema_version integer NOT NULL DEFAULT 3 CHECK (schema_version = 3),
  revision integer NOT NULL DEFAULT 0,
  history_position integer NOT NULL DEFAULT 0,
  history_tip integer NOT NULL DEFAULT 0,
  CHECK (0 <= history_position AND history_position <= history_tip AND history_tip <= revision),
  FOREIGN KEY(product_id,merchant_id) REFERENCES studio.products(id,merchant_id)
);
CREATE TABLE studio.canvas_history (
  canvas_id uuid NOT NULL REFERENCES studio.product_canvases(id) ON DELETE CASCADE,
  position integer NOT NULL,
  document jsonb NOT NULL,
  PRIMARY KEY (canvas_id,position)
);
