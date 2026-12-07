ALTER TABLE studio.library_assets ALTER COLUMN source_asset_id DROP NOT NULL;
CREATE TABLE studio.library_folders (
 id uuid PRIMARY KEY, merchant_id uuid NOT NULL REFERENCES studio.merchants(id), name varchar(120) NOT NULL,
 UNIQUE(merchant_id,id)
);
CREATE UNIQUE INDEX library_folder_name ON studio.library_folders(merchant_id,lower(name));
ALTER TABLE studio.library_assets ADD folder_id uuid,
 ADD FOREIGN KEY(merchant_id,folder_id) REFERENCES studio.library_folders(merchant_id,id);
CREATE TABLE studio.library_tags (
 id uuid PRIMARY KEY, merchant_id uuid NOT NULL REFERENCES studio.merchants(id), name varchar(80) NOT NULL,
 UNIQUE(merchant_id,id)
);
CREATE UNIQUE INDEX library_tag_name ON studio.library_tags(merchant_id,lower(name));
CREATE TABLE studio.library_asset_tags (
 merchant_id uuid NOT NULL, asset_id uuid NOT NULL, tag_id uuid NOT NULL, PRIMARY KEY(asset_id,tag_id),
 FOREIGN KEY(asset_id,merchant_id) REFERENCES studio.library_assets(id,merchant_id),
 FOREIGN KEY(merchant_id,tag_id) REFERENCES studio.library_tags(merchant_id,id) ON DELETE CASCADE
);
