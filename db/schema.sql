-- Business + auth schema for student homework system (PostgreSQL).
-- All application queries must use parameterized placeholders.

CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    create_time TEXT NOT NULL DEFAULT '',
    comment TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    birth_date TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS homeworks (
    id TEXT PRIMARY KEY,
    stu_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    date TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    accuracy DOUBLE PRECISION NOT NULL,
    performance TEXT NOT NULL DEFAULT '',
    module_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS defects (
    id TEXT PRIMARY KEY,
    stu_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    module_name TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    freq INTEGER NOT NULL DEFAULT 0,
    suggestion TEXT NOT NULL DEFAULT '',
    progress TEXT NOT NULL DEFAULT 'Not started'
);

CREATE TABLE IF NOT EXISTS knowledge_points (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    create_time TEXT NOT NULL DEFAULT '',
    parent_id TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_knowledge_points_name_lower
    ON knowledge_points (lower(name));

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TEXT NOT NULL DEFAULT '',
    email TEXT UNIQUE,
    display_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS user_permissions (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    perm_code TEXT NOT NULL,
    PRIMARY KEY (user_id, perm_code)
);

CREATE TABLE IF NOT EXISTS parent_students (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    PRIMARY KEY (user_id, student_id)
);

-- App-level config (e.g. photo-grade API). Not part of business JSON backup.
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
