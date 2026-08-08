"""Idempotent conversion of classic homework records to assessment facts."""

from __future__ import annotations

from datetime import datetime, timezone


def migrate_legacy_homework(homework_record, curriculum, store, *, transaction=None):
    """Create one clearly labelled synthetic item and response per old homework."""
    get = homework_record.get if isinstance(homework_record, dict) else lambda name, default=None: getattr(homework_record, name, default)
    source_id = str(get("id"))
    key = ("homework", source_id, "v1")
    if key in store.migration_map:
        return store.assessments[store.migration_map[key]]
    submitted_at = _parse_date(get("date", None))
    target = transaction or store
    assessment_id = target.new_id("legacy-assessment")
    item_id = target.new_id("legacy-item")
    attempt_id = target.new_id("legacy-attempt")
    response_id = target.new_id("legacy-response")
    kp_id = _knowledge_point_id(curriculum, get("module_name", ""))
    assessment = {
        "id": assessment_id, "title": get("content", "") or f"Legacy homework {source_id}",
        "curriculum_version_id": _curriculum_id(curriculum), "data_source": "LEGACY_IMPORT",
        "item_ids": [item_id], "created_at": datetime.now(timezone.utc),
    }
    item = {"id": item_id, "assessment_id": assessment_id, "prompt": get("content", ""),
            "maximum_score": 1.0, "kp_mappings": [{"kp_id": kp_id, "weight": 1.0}]}
    attempt = {"id": attempt_id, "assessment_id": assessment_id, "student_id": get("stu_id"),
               "submitted_at": submitted_at, "support_context": "UNKNOWN", "data_source": "LEGACY_IMPORT"}
    response = {
        "id": response_id, "attempt_id": attempt_id, "assessment_item_id": item_id,
        "score": min(1.0, max(0.0, float(get("accuracy", 0)))), "maximum_score": 1.0,
        "verification_status": "UNVERIFIED", "data_source": "LEGACY_IMPORT",
        "evidence_granularity": "ASSESSMENT_SUMMARY", "row_version": 1,
        "submitted_at": submitted_at, "support_context": "UNKNOWN",
    }
    target.save_assessment(assessment)
    target.save_item(item)
    target.save_attempt(attempt)
    target.save_response(response)
    store.migration_map[key] = assessment_id
    target.enqueue_outbox({
        "id": target.new_id("outbox"), "event_type": "RESPONSE_CHANGED",
        "aggregate_type": "item_response", "aggregate_id": response_id,
        "payload": {"student_id": get("stu_id"), "response_id": response_id},
        "idempotency_key": f"legacy-response:{source_id}:v1",
        "created_at": datetime.now(timezone.utc), "processed_at": None,
        "attempt_count": 0, "lease_token": "", "lease_until": None,
    })
    return assessment


def migrate_legacy_homework_batch(homework_records, curriculum, store) -> int:
    """Queue a legacy import as one application command transaction."""
    count = 0
    with store.transaction() as transaction:
        for homework in homework_records:
            before = len(store.migration_map)
            migrate_legacy_homework(homework, curriculum, store, transaction=transaction)
            if len(store.migration_map) > before:
                count += 1
        transaction.commit()
    return count


def _parse_date(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value:
        return datetime.fromisoformat(str(value)).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _curriculum_id(curriculum):
    return curriculum.get("id", "legacy-v1") if isinstance(curriculum, dict) else getattr(curriculum, "id", "legacy-v1")


def _knowledge_point_id(curriculum, module_name):
    if isinstance(curriculum, dict):
        return curriculum.get("knowledge_points", {}).get(module_name, module_name or "legacy-unknown")
    return module_name or "legacy-unknown"
