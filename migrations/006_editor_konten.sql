-- Versi 6: Editor Konten berbasis web.
--  * users.can_edit_content : izin membuat/mengubah konten (admin selalu boleh).
--  * content_documents      : draf dan konten terbit (body_html sudah disanitasi).
--  * media_files            : metadata gambar unggahan (berkasnya di instance/uploads/, bukan di database).
ALTER TABLE users ADD COLUMN can_edit_content INTEGER NOT NULL DEFAULT 0 CHECK (can_edit_content IN (0, 1));

CREATE TABLE IF NOT EXISTS content_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  author_id INTEGER NOT NULL REFERENCES users(id),
  module_key TEXT NOT NULL
    CHECK (module_key IN ('elearning', 'ecommerce', 'etutorial', 'portal', 'forum')),
  title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 150),
  slug TEXT UNIQUE,                             -- NULL selama draf; dibuat saat pertama kali diterbitkan
  body_html TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  published_at TEXT
);

CREATE TABLE IF NOT EXISTS media_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  stored_name TEXT NOT NULL UNIQUE,             -- <32 hex acak>.<ekstensi>; nama asli tidak pernah dipakai di disk
  original_name TEXT NOT NULL,
  mime_type TEXT NOT NULL CHECK (mime_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')),
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  width INTEGER, height INTEGER,
  sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_content_author          ON content_documents(author_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_content_published       ON content_documents(status, module_key, published_at);
CREATE INDEX IF NOT EXISTS idx_media_owner             ON media_files(owner_id);
