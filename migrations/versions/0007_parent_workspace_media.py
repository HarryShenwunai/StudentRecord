"""Parent workspace preferences, feature groups and private media metadata."""

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _table(bind, name: str, *columns, **kwargs) -> None:
    if sa.inspect(bind).has_table(name):
        return
    op.create_table(name, *columns, *kwargs.get("constraints", ()))


def upgrade() -> None:
    bind = op.get_bind()
    text = sa.Text()
    _table(
        bind,
        "user_capability_preferences",
        sa.Column("id", text, primary_key=True),
        sa.Column("user_id", text, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("capability", text, nullable=False),
        sa.Column("choice", text, nullable=False),
        sa.Column("value", text),
        sa.Column("selected_at", text),
        sa.Column("updated_at", text),
        constraints=(
            sa.UniqueConstraint("user_id", "capability", name="uq_user_capability_preference"),
            sa.CheckConstraint("choice IN ('external','local','disabled')", name="ck_capability_preference_choice"),
        ),
    )
    _table(
        bind,
        "private_media_objects",
        sa.Column("id", text, primary_key=True),
        sa.Column("owner_id", text, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("scope", text, nullable=False, server_default="user"),
        sa.Column("scope_id", text),
        sa.Column("backend", text, nullable=False),
        sa.Column("path", text, nullable=False),
        sa.Column("object_key", text, nullable=False, unique=True),
        sa.Column("mime_type", text, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("sha256", text, nullable=False),
        sa.Column("retention_until", text),
        sa.Column("status", text, nullable=False, server_default="ACTIVE"),
        sa.Column("deleted_at", text),
        sa.Column("created_at", text),
        constraints=(
            sa.CheckConstraint("backend IN ('local','r2','s3')", name="ck_private_media_backend"),
            sa.CheckConstraint("status IN ('ACTIVE','DELETED','PENDING_REVIEW')", name="ck_private_media_status"),
            sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 52428800", name="ck_private_media_size"),
        ),
    )
    _table(
        bind,
        "feature_group_configs",
        sa.Column("id", text, primary_key=True),
        sa.Column("group_key", text, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("FALSE")),
        sa.Column("force_off", sa.Boolean, nullable=False, server_default=sa.text("FALSE")),
        sa.Column("readiness", text, nullable=False, server_default="NOT_READY"),
        sa.Column("reason", text),
        sa.Column("updated_by", text),
        sa.Column("updated_at", text),
        constraints=(
            sa.UniqueConstraint("group_key", name="uq_feature_group_config_key"),
            sa.CheckConstraint("group_key IN ('assessment_mastery','diagnosis_intervention','ability_profile','parent_workspace')", name="ck_feature_group_key"),
        ),
    )
    _table(
        bind,
        "manual_media_reviews",
        sa.Column("id", text, primary_key=True),
        sa.Column("media_id", text, sa.ForeignKey("private_media_objects.id"), nullable=False),
        sa.Column("owner_id", text, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False),
        sa.Column("kind", text, nullable=False),
        sa.Column("status", text, nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("date", text), sa.Column("module_name", text), sa.Column("content", text),
        sa.Column("correct", sa.Integer), sa.Column("wrong", sa.Integer), sa.Column("total", sa.Integer),
        sa.Column("notes", text), sa.Column("markdown", text),
        sa.Column("ai_markdown", text), sa.Column("ai_status", text, nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("reviewer_id", text, sa.ForeignKey("users.id")),
        sa.Column("reviewed_at", text), sa.Column("rejection_reason", text),
        sa.Column("applied_homework_id", text, sa.ForeignKey("homeworks.id")),
        sa.Column("wrong_notebook_entry_id", text, sa.ForeignKey("wrong_notebook_entries.id")),
        sa.Column("created_at", text), sa.Column("updated_at", text),
        constraints=(
            sa.CheckConstraint("kind IN ('PHOTO_GRADE','WRONG_NOTEBOOK')", name="ck_manual_review_kind"),
            sa.CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED')", name="ck_manual_review_status"),
            sa.CheckConstraint("correct IS NULL OR correct >= 0", name="ck_manual_review_correct"),
            sa.CheckConstraint("wrong IS NULL OR wrong >= 0", name="ck_manual_review_wrong"),
            sa.CheckConstraint("total IS NULL OR total > 0", name="ck_manual_review_total"),
            sa.CheckConstraint("total IS NULL OR correct IS NULL OR wrong IS NULL OR correct + wrong <= total", name="ck_manual_review_bounds"),
            sa.CheckConstraint("ai_status IN ('PENDING_REVIEW','CONFIRMED','REJECTED')", name="ck_manual_review_ai_status"),
        ),
    )
    for name, table, columns in (
        ("idx_private_media_scope", "private_media_objects", ["scope", "scope_id", "status"]),
        ("idx_capability_preference_user", "user_capability_preferences", ["user_id"]),
        ("idx_feature_group_enabled", "feature_group_configs", ["enabled", "force_off"]),
        ("idx_manual_review_scope", "manual_media_reviews", ["student_id", "kind", "status"]),
    ):
        existing = {item["name"] for item in sa.inspect(bind).get_indexes(table)}
        if name not in existing:
            op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table in (
        ("idx_manual_review_scope", "manual_media_reviews"),
        ("idx_feature_group_enabled", "feature_group_configs"),
        ("idx_capability_preference_user", "user_capability_preferences"),
        ("idx_private_media_scope", "private_media_objects"),
    ):
        op.drop_index(name, table_name=table)
    for table in ("manual_media_reviews", "feature_group_configs", "private_media_objects", "user_capability_preferences"):
        op.drop_table(table)
