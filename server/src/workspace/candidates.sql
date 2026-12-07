CREATE TABLE studio.canvas_document_candidates (
  canvas_id uuid NOT NULL REFERENCES studio.product_canvases(id) ON DELETE CASCADE,
  node_id uuid NOT NULL,
  candidate jsonb,
  generation_id uuid,
  lease_until timestamptz,
  PRIMARY KEY(canvas_id,node_id)
);
