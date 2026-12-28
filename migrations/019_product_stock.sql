-- Stok produk. Baris lama mendapat default 10 agar katalog yang sudah ada tetap bisa dibeli.
ALTER TABLE products ADD COLUMN stock INTEGER NOT NULL DEFAULT 10 CHECK (stock >= 0);
