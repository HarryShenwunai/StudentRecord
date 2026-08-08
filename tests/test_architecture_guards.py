"""Self-contained import/write boundary checks for process entry points."""

from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINTS = [
    ROOT / "web_app.py",
    ROOT / "main.py",
    *(ROOT / "web").glob("**/*.py"),
    *(ROOT / "workers").glob("**/*.py"),
]
if (ROOT / "cli").exists():
    ENTRYPOINTS.extend((ROOT / "cli").glob("**/*.py"))
# Process adapters under ``services`` are also entrypoints.  They may compose
# an application worker service, but must not own backend/ORM business writes.
ENTRYPOINTS.extend((ROOT / "services").glob("*worker.py"))

APPLICATION_SERVICES = list((ROOT / "application" / "services").glob("**/*.py"))


def test_entrypoints_do_not_own_persistence_or_transactions() -> None:
    forbidden_modules = (
        "sqlalchemy",
        "infrastructure.persistence",
        "infrastructure.object_storage",
        "db.postgres_store",
        "services",
    )
    forbidden_names = {"Session", "AsyncSession", "Engine", "Repository", "MemoryAssessmentStore"}
    forbidden_calls = {
        "execute", "commit", "rollback", "add", "add_all", "delete", "flush",
    }
    legacy_write_calls = {
        "add_student", "update_student", "delete_student", "add_homework",
        "update_homework", "delete_homework", "add_defect", "update_defect",
        "delete_defect", "add_knowledge_point", "update_knowledge_point",
        "delete_knowledge_point", "batch_import_students", "batch_import_students_from_file",
    }
    forbidden_legacy_assessment_modules = {
        "application.services.assessment_service",
        "application.services.outbox_service",
    }
    forbidden_legacy_assessment_names = {
        "AssessmentService",
        "OutboxService",
        "claim_events",
        "process_one",
        "rebuild_student_knowledge",
        "rebuild_for_response",
    }
    forbidden_legacy_notebook_writes = {
        "create_wrong_notebook_upload", "confirm_wrong_notebook_upload",
        "update_wrong_notebook_markdown", "list_wrong_notebook_entries",
    }
    forbidden_assessment_store_reads = {
        "assessments", "assessment_items", "attempts", "responses",
        "get_assessment", "get_assessment_item", "get_attempt",
        "get_response_for_item",
    }
    violations: list[str] = []

    for path in ENTRYPOINTS:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    allowed_composition_import = (
                        path.name == "web_app.py"
                        and alias.name.startswith("infrastructure.object_storage")
                    )
                    if alias.name.startswith(forbidden_modules) and not allowed_composition_import:
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
                    if alias.name in forbidden_legacy_assessment_modules:
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                allowed_composition_import = (
                    path.name == "web_app.py"
                    and module.startswith("infrastructure.object_storage")
                )
                if module.startswith(forbidden_modules) and not allowed_composition_import:
                    violations.append(f"{path.name}:{node.lineno} imports {module}")
                if module in forbidden_legacy_assessment_modules:
                    violations.append(f"{path.name}:{node.lineno} imports {module}")
                for alias in node.names:
                    if alias.name in forbidden_names or alias.name.endswith("Repository"):
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
                    if alias.name in forbidden_legacy_assessment_names:
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                receiver = node.func.value
                receiver_name = receiver.id if isinstance(receiver, ast.Name) else ""
                persistence_receiver = receiver_name in {
                    "session", "engine", "connection", "conn", "uow", "store",
                }
                if node.func.attr in forbidden_calls and (
                    node.func.attr != "execute" or persistence_receiver
                ):
                    violations.append(f"{path.name}:{node.lineno} calls .{node.func.attr}()")
                if node.func.attr in forbidden_legacy_assessment_names:
                    violations.append(f"{path.name}:{node.lineno} calls .{node.func.attr}()")
                if node.func.attr in forbidden_legacy_notebook_writes:
                    violations.append(f"{path.name}:{node.lineno} calls legacy notebook .{node.func.attr}()")
                if (
                    node.func.attr in legacy_write_calls
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in {
                        "student_service", "homework_service", "defect_service", "knowledge_point_service",
                    }
                ):
                    violations.append(f"{path.name}:{node.lineno} calls legacy .{node.func.attr}()")
            elif isinstance(node, ast.Attribute) and node.attr in forbidden_assessment_store_reads:
                # Web/CLI/worker reads must go through AssessmentQueryService,
                # not the compatibility store's startup dictionaries/helpers.
                if isinstance(node.value, ast.Name) and node.value.id in {
                    "store", "assessment_store", "backend", "db_backend",
                }:
                    violations.append(f"{path.name}:{node.lineno} reads store.{node.attr}")
            elif isinstance(node, ast.Attribute) and node.attr in {"_uow", "uow_factory"}:
                violations.append(f"{path.name}:{node.lineno} reaches persistence boundary .{node.attr}")

    assert not violations, "entrypoint persistence boundary violations:\n" + "\n".join(violations)


def test_factory_has_no_legacy_postgres_runtime_reference() -> None:
    tree = ast.parse((ROOT / "db" / "factory.py").read_text(encoding="utf-8"))
    text = (ROOT / "db" / "factory.py").read_text(encoding="utf-8")
    assert "db.postgres_store" not in text
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "create_all"
        for node in ast.walk(tree)
    )


def test_application_services_do_not_bypass_repositories() -> None:
    """Application services may orchestrate repositories, never ORM sessions."""
    violations: list[str] = []
    # These files are deliberately isolated compatibility facades for the
    # pre-UoW classic/photo APIs.  New worker/domain services are not allowed
    # to reach the presentation-era ``services`` package.
    allow_legacy_adapter = {
        "legacy_compat.py", "classic_app_service.py",
        "settings_application_service.py", "wrong_notebook_application_service.py",
    }
    for path in APPLICATION_SERVICES:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if (alias.name == "services" or alias.name.startswith("services.")) and path.name not in allow_legacy_adapter:
                        violations.append(f"{path.name}:{node.lineno} imports legacy {alias.name}")
                    if alias.name.startswith("sqlalchemy") or alias.name.endswith("orm_models"):
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if (module == "services" or module.startswith("services.")) and path.name not in allow_legacy_adapter:
                    violations.append(f"{path.name}:{node.lineno} imports legacy {module}")
                if module.startswith("sqlalchemy") or module.endswith("orm_models"):
                    violations.append(f"{path.name}:{node.lineno} imports {module}")
            elif isinstance(node, ast.Attribute):
                if node.attr in {"session", "_session"}:
                    violations.append(f"{path.name}:{node.lineno} accesses .{node.attr}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    if node.func.attr in {"add", "add_all", "execute", "flush"} and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "session":
                        violations.append(f"{path.name}:{node.lineno} calls session.{node.func.attr}()")
                    if node.func.attr.endswith("_in_session"):
                        violations.append(f"{path.name}:{node.lineno} calls {node.func.attr}()")
        if path.name in allow_legacy_adapter:
            # The compatibility adapter is intentionally the one narrow bridge
            # to pre-UoW presentation services.
            violations = [v for v in violations if not v.startswith(path.name + ":")]
    assert not violations, "application service persistence violations:\n" + "\n".join(violations)
