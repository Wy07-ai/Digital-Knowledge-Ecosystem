-- Satu suka per pengguna untuk tiap topik atau balasan. Hapus ikut terhapus bersama induknya.
CREATE TABLE IF NOT EXISTS forum_reactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('thread', 'post')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_forum_reactions_target ON forum_reactions(target_type, target_id);

CREATE TRIGGER IF NOT EXISTS trg_forum_reactions_thread_ad
AFTER DELETE ON threads
BEGIN
  DELETE FROM forum_reactions WHERE target_type = 'thread' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_forum_reactions_post_ad
AFTER DELETE ON posts
BEGIN
  DELETE FROM forum_reactions WHERE target_type = 'post' AND target_id = OLD.id;
END;
