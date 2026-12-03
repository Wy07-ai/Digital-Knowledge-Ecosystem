-- Versi 5: preferensi Kontras tinggi (Pengaturan > Aksesibilitas) ikut akun Member.
-- NULL = belum pernah diatur di akun; perangkat memakai nilai lokalnya (dke:prefs) atau bawaan (mati).
ALTER TABLE user_settings ADD COLUMN high_contrast INTEGER CHECK (high_contrast IN (0, 1));
