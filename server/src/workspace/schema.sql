CREATE TABLE studio.merchants (
  id uuid PRIMARY KEY,
  name varchar(160) NOT NULL CHECK (length(trim(name)) > 0),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE studio.users (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL UNIQUE REFERENCES studio.merchants(id),
  email varchar(320) NOT NULL UNIQUE,
  password_hash text NOT NULL,
  display_name varchar(160) NOT NULL,
  is_operator boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE studio.auth_sessions (
  token_hash char(64) PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES studio.users(id),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auth_sessions_user ON studio.auth_sessions(user_id);
CREATE TABLE studio.auth_attempts (
  key char(64) PRIMARY KEY,
  window_start timestamptz NOT NULL DEFAULT now(),
  attempts integer NOT NULL CHECK (attempts > 0)
);
CREATE TABLE studio.products (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  name varchar(160) NOT NULL CHECK (length(trim(name)) > 0),
  category varchar(160),
  source_note text,
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, merchant_id)
);
CREATE INDEX products_merchant_page ON studio.products(merchant_id, created_at DESC, id DESC);
CREATE TABLE studio.media_objects (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  storage_path text NOT NULL UNIQUE,
  mime_type text NOT NULL CHECK (mime_type IN ('image/png', 'image/jpeg', 'image/webp')),
  byte_size integer NOT NULL CHECK (byte_size > 0),
  width integer NOT NULL CHECK (width > 0),
  height integer NOT NULL CHECK (height > 0),
  sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, merchant_id)
);
CREATE TABLE studio.product_image_assets (
  id uuid PRIMARY KEY,
  merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  product_id uuid NOT NULL,
  media_object_id uuid NOT NULL,
  display_name varchar(160) NOT NULL CHECK (length(trim(display_name)) > 0),
  origin_type text NOT NULL DEFAULT 'upload' CHECK (origin_type IN ('upload', 'workflow_generation', 'image_session_attach', 'local_edit')),
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (product_id, merchant_id) REFERENCES studio.products(id, merchant_id),
  FOREIGN KEY (media_object_id, merchant_id) REFERENCES studio.media_objects(id, merchant_id)
);
CREATE INDEX product_assets_page ON studio.product_image_assets(product_id, created_at DESC, id DESC);
