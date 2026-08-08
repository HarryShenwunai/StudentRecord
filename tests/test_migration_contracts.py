"""Static migration/compose contracts; CI runs the real PostgreSQL upgrade."""

from pathlib import Path

from application.feature_flags import ALEMBIC_HEAD
from infrastructure.persistence.orm_models import (
    ItemKnowledgeMapping, ItemResponse, ItemVersion, RubricScore,
)
from sqlalchemy import Numeric


ROOT = Path(__file__).resolve().parents[1]


def test_alembic_chain_is_linear_through_legacy_seed_head():
    revisions = sorted((ROOT / "migrations" / "versions").glob("*.py"))
    names = {path.stem.split("_", 1)[0] for path in revisions}
    assert {f"000{i}" for i in range(1, 10)} <= names
    assert ALEMBIC_HEAD == "0009"
    assert "down_revision = \"0007\"" in (ROOT / "migrations" / "versions" / "0008_exact_assessment_scores.py").read_text(encoding="utf-8")
    seed = (ROOT / "migrations" / "versions" / "0009_seed_legacy_curriculum.py").read_text(encoding="utf-8")
    assert 'revision = "0009"' in seed and 'down_revision = "0008"' in seed
    assert "legacy-v1" in seed


def test_numeric_columns_match_0008_contract():
    for column in (
        ItemVersion.__table__.c.maximum_score,
        ItemKnowledgeMapping.__table__.c.weight,
        ItemResponse.__table__.c.score,
        ItemResponse.__table__.c.maximum_score,
        RubricScore.__table__.c.score,
        RubricScore.__table__.c.maximum_score,
    ):
        assert isinstance(column.type, Numeric)
        assert column.type.precision == 12 and column.type.scale == 6
        assert column.type.asdecimal is True


def test_compose_has_three_runtime_processes_and_shared_media():
    compose = (ROOT.parent / "docker-compose.yml").read_text(encoding="utf-8")
    for service in ("web:", "mastery-worker:", "wrong-notebook-worker:", "postgres:", "migrate:"):
        assert service in compose
    assert "private_media" in compose
    assert 'command: ["alembic", "upgrade", "head"]' in compose
    assert "service_completed_successfully" in compose
    assert 'MASTERY_WORKER_ENABLED: "1"' in compose


def test_alembic_env_selects_psycopg3_for_bare_postgres_urls():
    env = (ROOT / "migrations" / "env.py").read_text(encoding="utf-8")
    assert 'postgresql+psycopg://' in env
    assert '_normalize_database_url' in env
