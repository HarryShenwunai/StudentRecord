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

-- Wrong-notebook entries: independent of AppData / students FK.
-- No stu_id REFERENCES students — save_app_data() deletes/rebuilds students.
CREATE TABLE IF NOT EXISTS wrong_notebook_entries (
    id TEXT PRIMARY KEY,
    stu_id TEXT NOT NULL,
    created_by TEXT NOT NULL,
    client_request_id TEXT NOT NULL,
    object_key TEXT NOT NULL UNIQUE,
    original_filename TEXT NOT NULL DEFAULT '',
    image_mime TEXT NOT NULL DEFAULT 'image/webp',
    image_bytes INTEGER NOT NULL,
    image_width INTEGER NOT NULL DEFAULT 0,
    image_height INTEGER NOT NULL DEFAULT 0,
    object_etag TEXT NOT NULL DEFAULT '',
    upload_status TEXT NOT NULL DEFAULT 'issued',
    ai_status TEXT NOT NULL DEFAULT 'waiting_upload',
    ai_generation INTEGER NOT NULL DEFAULT 1,
    ai_attempts INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT NOT NULL DEFAULT '',
    lease_until TIMESTAMPTZ,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ai_markdown TEXT NOT NULL DEFAULT '',
    markdown TEXT NOT NULL DEFAULT '',
    markdown_source TEXT NOT NULL DEFAULT 'none',
    ai_model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    ai_error_code TEXT NOT NULL DEFAULT '',
    ai_error_message TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    ai_started_at TIMESTAMPTZ,
    ai_completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ,
    object_delete_attempts INTEGER NOT NULL DEFAULT 0,
    next_cleanup_at TIMESTAMPTZ,
    cleanup_lease_token TEXT NOT NULL DEFAULT '',
    cleanup_lease_until TIMESTAMPTZ,
    UNIQUE (created_by, client_request_id),
    CHECK (image_mime = 'image/webp'),
    CHECK (image_bytes > 0 AND image_bytes <= 5242880),
    CHECK (upload_status IN ('issued', 'ready', 'failed')),
    CHECK (ai_status IN (
        'waiting_upload', 'pending', 'processing',
        'done', 'failed', 'cancelled'
    )),
    CHECK (markdown_source IN ('none', 'ai', 'user')),
    CHECK (ai_generation > 0),
    CHECK (ai_attempts >= 0),
    CHECK (version > 0)
);

CREATE INDEX IF NOT EXISTS idx_wrong_notebook_list
    ON wrong_notebook_entries (stu_id, created_at DESC)
    WHERE deleted_at IS NULL;

-- Global list ordering (all students / admin view).
CREATE INDEX IF NOT EXISTS idx_wrong_notebook_created
    ON wrong_notebook_entries (created_at DESC, id DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_wrong_notebook_queue
    ON wrong_notebook_entries (next_attempt_at, created_at)
    WHERE ai_status = 'pending' AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_wrong_notebook_lease
    ON wrong_notebook_entries (lease_until)
    WHERE ai_status = 'processing' AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_wrong_notebook_cleanup
    ON wrong_notebook_entries (next_cleanup_at, created_at)
    WHERE deleted_at IS NOT NULL OR upload_status = 'issued';
