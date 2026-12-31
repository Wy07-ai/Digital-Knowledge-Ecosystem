-- Satu simpan per pengguna untuk tiap artikel Portal atau kelas E-Learning.
CREATE TABLE IF NOT EXISTS saved_items (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('article', 'course')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_saved_items_user ON saved_items(user_id, created_at);

CREATE TRIGGER IF NOT EXISTS trg_saved_items_article_ad
AFTER DELETE ON articles
BEGIN
  DELETE FROM saved_items WHERE target_type = 'article' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_saved_items_course_ad
AFTER DELETE ON courses
BEGIN
  DELETE FROM saved_items WHERE target_type = 'course' AND target_id = OLD.id;
END;
