-- Satu penilaian per pengguna untuk tiap tutorial atau artikel.
CREATE TABLE IF NOT EXISTS content_ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('tutorial', 'article')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  comment TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_content_ratings_target ON content_ratings(target_type, target_id);

CREATE TRIGGER IF NOT EXISTS trg_content_ratings_tutorial_ad
AFTER DELETE ON tutorials
BEGIN
  DELETE FROM content_ratings WHERE target_type = 'tutorial' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_content_ratings_article_ad
AFTER DELETE ON articles
BEGIN
  DELETE FROM content_ratings WHERE target_type = 'article' AND target_id = OLD.id;
END;
