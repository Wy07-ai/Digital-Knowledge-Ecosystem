-- Tambah status pesanan completed. CHECK tidak bisa diubah, jadi tabel orders dibangun ulang.
CREATE TABLE orders_new (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_code TEXT NOT NULL UNIQUE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  total INTEGER NOT NULL CHECK (total >= 0),
  status TEXT NOT NULL DEFAULT 'paid'
    CHECK (status IN ('pending', 'paid', 'completed', 'cancelled')),
  payment_method TEXT
    CHECK (payment_method IS NULL OR payment_method IN ('transfer', 'e-wallet', 'kartu')),
  recipient_name TEXT, address TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO orders_new (id, order_code, user_id, total, status, payment_method, recipient_name, address, created_at)
  SELECT id, order_code, user_id, total, status, payment_method, recipient_name, address, created_at FROM orders;
DROP TABLE orders;
ALTER TABLE orders_new RENAME TO orders;
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
