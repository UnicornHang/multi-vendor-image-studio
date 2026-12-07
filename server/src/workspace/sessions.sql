CREATE TABLE studio.image_sessions (
  id uuid PRIMARY KEY, merchant_id uuid NOT NULL REFERENCES studio.merchants(id),
  title varchar(255) NOT NULL, revision bigint NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(id,merchant_id)
);
CREATE INDEX image_sessions_page ON studio.image_sessions(merchant_id,created_at DESC,id DESC);
CREATE TABLE studio.image_tasks (
  id uuid PRIMARY KEY, session_id uuid NOT NULL, merchant_id uuid NOT NULL,
  request_key uuid NOT NULL, prompt text NOT NULL, provider text NOT NULL, model text NOT NULL, aspect text NOT NULL,
  base_id uuid, reference_ids uuid[] NOT NULL, candidate_count integer NOT NULL CHECK(candidate_count BETWEEN 1 AND 10),
  completed integer NOT NULL DEFAULT 0, attempt integer NOT NULL DEFAULT 1, lease uuid, dispatch_started boolean NOT NULL DEFAULT false, lease_until timestamptz,
  status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed','cancelled','unknown')),
  message text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now(),
  history_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY(session_id,merchant_id) REFERENCES studio.image_sessions(id,merchant_id),
  UNIQUE(session_id,request_key), UNIQUE(id,session_id,merchant_id)
);
CREATE UNIQUE INDEX image_session_active ON studio.image_tasks(session_id) WHERE status IN ('queued','running','unknown');
CREATE INDEX image_task_queue ON studio.image_tasks(created_at,id) WHERE status='queued';
CREATE INDEX image_task_history ON studio.image_tasks(session_id,history_at DESC,id DESC);
CREATE TABLE studio.session_images (
  id uuid PRIMARY KEY, session_id uuid NOT NULL, merchant_id uuid NOT NULL, media_object_id uuid NOT NULL,
  name varchar(160) NOT NULL, removed boolean NOT NULL DEFAULT false, task_id uuid, candidate_index integer, created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY(session_id,merchant_id) REFERENCES studio.image_sessions(id,merchant_id),
  FOREIGN KEY(task_id,session_id,merchant_id) REFERENCES studio.image_tasks(id,session_id,merchant_id),
  FOREIGN KEY(media_object_id,merchant_id) REFERENCES studio.media_objects(id,merchant_id),
  UNIQUE(task_id,candidate_index), UNIQUE(id,merchant_id),
  CHECK((task_id IS NULL) = (candidate_index IS NULL))
);
ALTER TABLE studio.product_image_assets ADD source_session_image_id uuid,
  ADD FOREIGN KEY(source_session_image_id,merchant_id) REFERENCES studio.session_images(id,merchant_id),
  ADD UNIQUE(product_id,source_session_image_id);
CREATE TABLE studio.generation_accounts (
  merchant_id uuid PRIMARY KEY REFERENCES studio.merchants(id), units integer NOT NULL CHECK(units>=0)
);
CREATE TABLE studio.generation_holds (
  task_id uuid NOT NULL REFERENCES studio.image_tasks(id), attempt integer NOT NULL,
  merchant_id uuid NOT NULL REFERENCES studio.generation_accounts(merchant_id),
  status text NOT NULL CHECK(status IN ('reserved','settled','released','unknown')),
  start_completed integer NOT NULL DEFAULT 0, PRIMARY KEY(task_id,attempt)
);
CREATE INDEX generation_holds_owner ON studio.generation_holds(merchant_id,status);
CREATE FUNCTION studio.bump_image_session() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE studio.image_sessions SET revision=revision+1 WHERE id=NEW.session_id;
  RETURN NEW;
END $$;
CREATE TRIGGER session_task_change AFTER INSERT OR UPDATE OF status,completed ON studio.image_tasks
  FOR EACH ROW EXECUTE FUNCTION studio.bump_image_session();
CREATE TRIGGER session_image_change AFTER INSERT OR UPDATE OF removed ON studio.session_images
  FOR EACH ROW EXECUTE FUNCTION studio.bump_image_session();
