CREATE TABLE IF NOT EXISTS creator_permissions (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  module_key TEXT NOT NULL CHECK (module_key IN ('ecommerce', 'elearning', 'etutorial', 'portal', 'forum')),
  granted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, module_key)
);

INSERT OR IGNORE INTO creator_permissions (user_id, module_key)
SELECT u.id, modules.module_key
  FROM users u
 CROSS JOIN (
   SELECT 'ecommerce' AS module_key
   UNION ALL SELECT 'elearning'
   UNION ALL SELECT 'etutorial'
   UNION ALL SELECT 'portal'
   UNION ALL SELECT 'forum'
 ) AS modules
 WHERE u.can_edit_content = 1;

UPDATE users SET can_edit_content = 0 WHERE can_edit_content = 1;

ALTER TABLE content_documents ADD COLUMN publication_status TEXT NOT NULL DEFAULT 'draft'
  CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected'));
ALTER TABLE content_documents ADD COLUMN rejection_reason TEXT;

UPDATE content_documents
   SET publication_status = CASE WHEN status = 'published' THEN 'approved' ELSE 'draft' END;

CREATE INDEX IF NOT EXISTS idx_creator_permissions_user ON creator_permissions(user_id, module_key);
CREATE INDEX IF NOT EXISTS idx_content_publication ON content_documents(publication_status, module_key, published_at);
