"""Mastery rebuild and evidence-view use cases."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import os
from typing import Any, Mapping, Optional

from application.dto import ParentEvidenceRow, ParentReportDTO, TeacherEvidenceRow
from domain.mastery import BetaModel, EvidenceBuilder, MasteryPolicy, PolicyEvaluator


def rebuild_student_knowledge(
    student_id: str,
    knowledge_point_id: str,
    as_of: Optional[datetime],
    store: Any,
    policy: Optional[MasteryPolicy] = None,
    model_def: Optional[dict] = None,
    writer: Any | None = None,
):
    """Full recalculation for one student/knowledge-point as of a timestamp."""
    policy = policy or MasteryPolicy()
    as_of = as_of or datetime.now(timezone.utc)
    contributions, matched = [], []
    for response in store.responses.values():
        attempt = store.attempts[response["attempt_id"]]
        if attempt["student_id"] != student_id:
            continue
        item = store.assessment_items[response["assessment_item_id"]]
        for mapping in item["kp_mappings"]:
            if mapping["kp_id"] != knowledge_point_id:
                continue
            prior = _prior_same_item(store, response, attempt["submitted_at"])
            contribution = EvidenceBuilder(policy).build_evidence_contribution(
                score=response["score"],
                maximum_score=response["maximum_score"],
                mapping_weight=float(mapping["weight"]),
                support_context=response["support_context"],
                verification_status=response["verification_status"],
                submitted_at=attempt["submitted_at"],
                as_of=as_of,
                prior_same_item_at=prior,
            )
            contributions.append(contribution)
            matched.append((response, attempt, item, contribution))
    posterior = BetaModel().calculate(contributions)
    dates = {attempt["submitted_at"].date() for _, attempt, _, _ in matched}
    items = {item["id"] for _, _, item, _ in matched}
    assessments = {item.get("assessment_id") for _, _, item, _ in matched}
    independent_count = sum(
        1 for response, _, _, _ in matched if response.get("support_context") == "INDEPENDENT"
    )
    delayed_independent = any(
        contribution.attempt_weight == 1.0
        and response["support_context"] == "INDEPENDENT"
        and _prior_same_item(store, response, attempt["submitted_at"]) is not None
        for response, attempt, _, contribution in matched
    )
    metrics = {
        "effective_evidence_weight": sum(c.total_weight for c in contributions),
        "raw_response_count": len(matched),
        "distinct_date_count": len(dates),
        "distinct_item_count": len(items),
        "distinct_assessment_count": len(assessments),
        "independent_count": independent_count,
        "delayed_independent_count": 1 if delayed_independent else 0,
        "credible_interval_width": posterior.width,
        "credible_interval_lower": posterior.lower,
        "credible_interval_upper": posterior.upper,
        "has_delayed_independent_evidence": delayed_independent,
    }
    status = PolicyEvaluator(policy).evaluate_status(metrics)
    input_hash = sha256(
        repr([(r["id"], r["row_version"]) for r, *_ in matched]).encode()
    ).hexdigest()
    model_id = model_def.get("id", "default") if isinstance(model_def, dict) else "default"
    model_version = model_def.get("model_version", "beta-v1") if isinstance(model_def, dict) else "beta-v1"
    policy_version = getattr(policy, "version", "policy-v1")
    policy_hash = sha256(policy_version.encode()).hexdigest()
    code_version = os.environ.get("APP_CODE_VERSION", "assessment-mastery-v2")
    code_hash = sha256(code_version.encode()).hexdigest()
    dependency_version = os.environ.get("MASTERY_DEPENDENCY_VERSION", "python-domain-v1")
    dependency_hash = sha256(dependency_version.encode()).hexdigest()
    key = f"{model_id}:{student_id}:{knowledge_point_id}:{as_of.isoformat()}:{input_hash}"
    run = store.model_runs.get(key)
    if run is None:
        run = {
            "id": store.new_id("model-run"),
            "idempotency_key": key,
            "student_id": student_id,
            "knowledge_point_id": knowledge_point_id,
            "as_of": as_of,
            "input_data_hash": input_hash,
            "status": "completed",
            "model_version": model_version,
            "policy_version": policy_version,
            "policy_hash": policy_hash,
            "code_hash": code_hash,
            "dependency_hash": dependency_hash,
        }
        store.model_runs[key] = run
        save_model_run = getattr(writer, "save_model_run", None) if writer is not None else getattr(store, "save_model_run", None)
        if save_model_run is not None:
            save_model_run(key, run)
    else:
        existing_snapshot = store.mastery_snapshots.get((student_id, knowledge_point_id))
        if existing_snapshot and existing_snapshot.get("model_run_id") == run.get("id"):
            # Same input/policy/model hash is an idempotent replay.  Do not
            # create a second snapshot for the unique model-run scope.
            return existing_snapshot, run
    snapshot = {
        **metrics,
        "id": store.new_id("snapshot"),
        "model_run_id": run["id"],
        "student_id": student_id,
        "knowledge_point_id": knowledge_point_id,
        "posterior_alpha": posterior.alpha,
        "posterior_beta": posterior.beta,
        "mastery_mean": posterior.mean,
        "status": status,
        "policy_version": policy_version,
        "policy_hash": policy_hash,
        "code_hash": code_hash,
        "dependency_hash": dependency_hash,
        "model_version": model_version,
        "calculated_at": as_of,
        "contributions": [
            {
                "response_id": response["id"],
                "normalized_score": contribution.normalized_score,
                "total_weight": contribution.total_weight,
                "mapping_weight": contribution.mapping_weight,
                "context_weight": contribution.context_weight,
                "attempt_weight": contribution.attempt_weight,
                "recency_weight": contribution.recency_weight,
                "validity_weight": contribution.validity_weight,
                "granularity": response.get("evidence_granularity", "ITEM"),
                "data_source": response.get("data_source", "LIVE"),
            }
            for response, _, _, contribution in matched
        ],
    }
    store.mastery_snapshots[(student_id, knowledge_point_id)] = snapshot
    save_snapshot = getattr(writer, "save_snapshot", None) if writer is not None else getattr(store, "save_snapshot", None)
    if save_snapshot is not None:
        save_snapshot((student_id, knowledge_point_id), snapshot)
    return snapshot, run


def rebuild_for_response(
    store: Any,
    event: Mapping[str, Any],
    as_of: Optional[datetime] = None,
    *,
    writer: Any | None = None,
    policy: Optional[MasteryPolicy] = None,
    model_def: Optional[dict] = None,
) -> list:
    """Process an outbox RESPONSE_CHANGED event: rebuild all KPs touched by the response."""
    payload = event.get("payload") or {}
    if isinstance(payload, str):
        import json

        payload = json.loads(payload)
    response_id = payload.get("response_id") or event.get("aggregate_id")
    response = store.responses.get(response_id)
    if response is None:
        return []
    attempt = store.attempts[response["attempt_id"]]
    item = store.assessment_items[response["assessment_item_id"]]
    student_id = attempt["student_id"]
    results = []
    for mapping in item.get("kp_mappings", []):
        snap, run = rebuild_student_knowledge(
            student_id, mapping["kp_id"], as_of, store,
            policy=policy, model_def=model_def, writer=writer,
        )
        results.append((snap, run))
    return results


def teacher_evidence_report(student_id: str, store: Any) -> dict[str, Any]:
    """Teacher Operate DTO: snapshots plus weight-level detail."""
    snapshots = []
    for (sid, kp_id), snap in store.mastery_snapshots.items():
        if sid != student_id:
            continue
        snapshots.append(
            {
                "knowledge_point_id": kp_id,
                "status": snap["status"],
                "mastery_mean": snap.get("mastery_mean"),
                "credible_interval_lower": snap.get("credible_interval_lower"),
                "credible_interval_upper": snap.get("credible_interval_upper"),
                "credible_interval_width": snap.get("credible_interval_width"),
                "effective_evidence_weight": snap.get("effective_evidence_weight"),
                "raw_response_count": snap.get("raw_response_count"),
                "distinct_item_count": snap.get("distinct_item_count"),
                "distinct_date_count": snap.get("distinct_date_count"),
                "independent_count": snap.get("independent_count"),
                "delayed_independent_count": snap.get("delayed_independent_count"),
                "model_version": snap.get("model_version"),
                "policy_version": snap.get("policy_version"),
                "model_run_id": snap.get("model_run_id"),
                "legacy_summary": any(
                    c.get("granularity") == "ASSESSMENT_SUMMARY"
                    for c in snap.get("contributions", [])
                ),
                "contributions": snap.get("contributions", []),
            }
        )
    snapshots.sort(key=lambda r: (r["status"] != "INSUFFICIENT_EVIDENCE", r.get("mastery_mean") or 0))
    return {"student_id": student_id, "snapshots": snapshots}


def parent_evidence_report(student_id: str, store: Any) -> dict[str, Any]:
    """Parent Read DTO: no raw weights, AI confidence, or admin params."""
    mastering, needs_support, insufficient = [], [], []
    for (sid, kp_id), snap in store.mastery_snapshots.items():
        if sid != student_id:
            continue
        status = snap["status"]
        # Parents never see weakness when evidence is insufficient.
        row = {
            "knowledge_point_id": kp_id,
            "status": status,
            "evidence_sufficient": status != "INSUFFICIENT_EVIDENCE",
            "label": _parent_status_label(status),
        }
        if status == "INSUFFICIENT_EVIDENCE":
            insufficient.append(row)
        elif status in ("NEEDS_SUPPORT",):
            needs_support.append(row)
        elif status in ("SECURE", "PROFICIENT", "DEVELOPING"):
            mastering.append(row)
    return {
        "student_id": student_id,
        "mastering": mastering,
        "needs_support": needs_support,
        "insufficient": insufficient,
        "updated_at": max(
            (s.get("calculated_at") for (sid, _), s in store.mastery_snapshots.items() if sid == student_id),
            default=None,
        ),
    }


def teacher_evidence_view(student_id, knowledge_point_id, store):
    rows = []
    for response in store.responses.values():
        attempt = store.attempts[response["attempt_id"]]
        item = store.assessment_items[response["assessment_item_id"]]
        if attempt["student_id"] == student_id and any(
            m["kp_id"] == knowledge_point_id for m in item["kp_mappings"]
        ):
            rows.append(
                TeacherEvidenceRow(
                    response["id"],
                    knowledge_point_id,
                    response["score"] / response["maximum_score"],
                    0.0,
                    attempt["submitted_at"],
                    response["verification_status"],
                )
            )
    return rows


def parent_evidence_view(student_id, knowledge_point_id, store):
    snapshot = store.mastery_snapshots.get((student_id, knowledge_point_id))
    rows = [
        ParentEvidenceRow(
            knowledge_point_id, r.normalized_score, r.submitted_at, r.verification_status
        )
        for r in teacher_evidence_view(student_id, knowledge_point_id, store)
    ]
    return ParentReportDTO(
        student_id,
        knowledge_point_id,
        snapshot["status"] if snapshot else "INSUFFICIENT_EVIDENCE",
        snapshot["mastery_mean"] if snapshot else None,
        rows,
    )


def _parent_status_label(status: str) -> str:
    return {
        "INSUFFICIENT_EVIDENCE": "证据不足",
        "NEEDS_SUPPORT": "需要支持",
        "DEVELOPING": "正在掌握",
        "SECURE": "掌握较稳",
        "PROFICIENT": "掌握较稳",
    }.get(status, status)


def _prior_same_item(store, response, submitted_at):
    priors = [
        store.attempts[r["attempt_id"]]["submitted_at"]
        for r in store.responses.values()
        if r["assessment_item_id"] == response["assessment_item_id"]
        and r["id"] != response["id"]
        and store.attempts[r["attempt_id"]]["submitted_at"] < submitted_at
    ]
    return max(priors) if priors else None
