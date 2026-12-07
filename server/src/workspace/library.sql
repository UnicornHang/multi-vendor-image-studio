ALTER TABLE studio.product_image_assets ADD UNIQUE (id, merchant_id);
CREATE TABLE studio.library_assets (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  source_asset_id uuid NOT NULL,
  media_object_id uuid NOT NULL,
  display_name varchar(160) NOT NULL,
  archived boolean NOT NULL DEFAULT false,
  revision integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, merchant_id),
  UNIQUE (merchant_id, media_object_id),
  FOREIGN KEY (source_asset_id, merchant_id) REFERENCES studio.product_image_assets(id, merchant_id),
  FOREIGN KEY (media_object_id, merchant_id) REFERENCES studio.media_objects(id, merchant_id)
);
CREATE INDEX library_page ON studio.library_assets(merchant_id,archived,created_at DESC,id DESC);
ALTER TABLE studio.product_image_assets ADD COLUMN source_library_id uuid,
  ADD FOREIGN KEY (source_library_id, merchant_id) REFERENCES studio.library_assets(id, merchant_id),
  ADD UNIQUE (product_id,source_library_id);
ALTER TABLE studio.product_image_assets DROP CONSTRAINT product_image_assets_origin_type_check;
ALTER TABLE studio.product_image_assets ADD CHECK (origin_type IN ('upload','workflow_generation','image_session_attach','local_edit','library'));
