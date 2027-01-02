"""Validate the W000 Q3/Q4/Q5 review artifact package."""

from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
QUARANTINE_MANIFEST = "quarantine/ABACUS/MANIFEST.json"
REQUIRED_EXTERNALIZED_ARTIFACTS = {
    "tender-supplier-a-intent": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/WHAT_SUPPLIER_A_IS_REALLY_ASKING.md",
        "provenance_path": "tender_library/PROVENANCE.csv",
        "sha256": "03a0d496913d642102358492a2000363e61fde352159dfc67fa43559584c3a45",
    },
    "tender-readme": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/README.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "4bea10e931f46e04763adeeea558c936f85a8830de6bfbc01a67784b746d499d",
    },
    "tender-main-register": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/MAIN_QA_REGISTER.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "27b55204416d7dabcb685fe5b61dac4395da0a64788a0dd3980654f968461069",
    },
    "tender-compendium": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/COMPENDIUM.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "4e1b11ddf3d37a1ee793c7023c1549a8e5245205e11b3365af60d2cd22dd0804",
    },
    "tender-management-summary": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/MANAGEMENT_SUMMARY.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "71eac6de88a73cbe3f19ed184aa088ff0ae1d2069df8a3689e3f2d07191c66ae",
    },
    "tender-gap-summary": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/CONTRACTUAL_GAPS.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "dc863082b6887eec685a14d151a705086b926b0edccf44b167d4efa63af918da",
    },
    "tender-review-deck": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/Q3_Q4_Q5/review_deck.html",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "f7344cb025e8beb0769d1577f04e55984cea35a35c2b28fcd171f5349963bd49",
    },
    "line-s-response-package": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/qps_line_s_recovery/applicant_response_package.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "79f1ade5e7bf4cad28b6f563da2cba940570706c7d6aad434216d3db590dc51a",
    },
    "line-s-response-package-generated": {
        "state": "externalized_private",
        "external_repo": "GBOGEB/cryoplant-project",
        "original_path": "docs/qps_line_s_recovery/generated/applicant_response_package.GENERATED.md",
        "provenance_path": QUARANTINE_MANIFEST,
        "sha256": "d3c723ee6cba1af7a21f5ddcf92b4eb65ee7c8b8386d588d9dd8637aeedfb58d",
    },
}
REQUIRED_SSOT_IDS = {"SSOT-Q3", "SSOT-Q4", "SSOT-Q5", "SSOT-CG"}
REQUIRED_GAP_IDS = {f"CG-{index:02d}" for index in range(1, 9)}
REQUIRED_DOMAINS = {
    "ssot_registry",
    "contractual_gap_register",
    "governance_controls",
    "ci_cd_scaffolding",
    "tender_review_package",
}
REQUIRED_REVIEW_GATES = {
    "Technical Review",
    "Contract Review",
    "Procurement Review",
    "Publish Approval",
}


def _read_yaml(path: Path) -> Dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        data = yaml.safe_load(stream)
    return data if isinstance(data, dict) else {}


def _require_fields(
    errors: List[str],
    label: str,
    item: Dict[str, Any],
    fields: Sequence[str],
) -> None:
    for field in fields:
        if not item.get(field):
            errors.append(f"{label} is missing {field}")


def _validate_paths(errors: List[str], paths: Iterable[str]) -> None:
    for relative_path in paths:
        if not (REPO_ROOT / relative_path).is_file():
            errors.append(f"Missing required file: {relative_path}")


def _validate_ssot(errors: List[str]) -> None:
    registry = _read_yaml(REPO_ROOT / "ssot/ssot_items.yaml")
    items = registry.get("ssot_items", [])
    ids = {item.get("id") for item in items if isinstance(item, dict)}
    for missing_id in sorted(REQUIRED_SSOT_IDS - ids):
        errors.append(f"Missing SSOT registry item: {missing_id}")
    for item in items:
        if isinstance(item, dict) and item.get("id") in REQUIRED_SSOT_IDS:
            _require_fields(
                errors,
                item["id"],
                item,
                ("name", "source", "owner", "status", "linked_artifacts"),
            )


def _validate_gaps(errors: List[str]) -> None:
    register = _read_yaml(REPO_ROOT / "ssot/contractual_gap_register.yaml")
    gaps = register.get("contractual_gaps", [])
    ids = {gap.get("id") for gap in gaps if isinstance(gap, dict)}
    for missing_id in sorted(REQUIRED_GAP_IDS - ids):
        errors.append(f"Missing contractual gap: {missing_id}")
    for gap in gaps:
        if isinstance(gap, dict) and gap.get("id") in REQUIRED_GAP_IDS:
            _require_fields(
                errors,
                gap["id"],
                gap,
                (
                    "title",
                    "related_question",
                    "ssot_id",
                    "severity",
                    "status",
                    "owner",
                    "resolution_path",
                    "review_gate",
                ),
            )


def _validate_governance(errors: List[str]) -> None:
    controls = _read_yaml(REPO_ROOT / "governance/pr_review_control.yaml")
    pr_control = controls.get("pr_control", {})
    for field in (
        "required_reviewers",
        "require_ssot_traceability",
        "require_rtm_reference",
        "require_management_review",
    ):
        if field not in pr_control:
            errors.append(f"PR control is missing {field}")

    policy = _read_yaml(REPO_ROOT / "governance/review_gate_policy.yaml")
    gates = policy.get("review_gates", {})
    gate_names = {
        gate.get("name")
        for gate in gates.values()
        if isinstance(gate, dict) and gate.get("name")
    }
    for gate_name in sorted(REQUIRED_REVIEW_GATES - gate_names):
        errors.append(f"Missing review gate: {gate_name}")


def _validate_manifest(errors: List[str]) -> None:
    manifest = _read_yaml(REPO_ROOT / "ssot/review_artifact_manifest.yaml")
    artifacts = manifest.get("artifacts", [])
    domains = set()
    paths = []
    externalized_ids = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            errors.append("Manifest artifact entries must be mappings")
            continue

        artifact_id = artifact.get("id", "artifact")
        _require_fields(errors, artifact_id, artifact, ("id", "domain"))

        if artifact.get("domain"):
            domains.add(artifact["domain"])

        if artifact.get("state") == "externalized_private":
            _require_fields(
                errors,
                artifact_id,
                artifact,
                (
                    "external_repo",
                    "original_path",
                    "provenance_path",
                    "sha256",
                ),
            )
            externalized_ids.add(artifact_id)
            expected = REQUIRED_EXTERNALIZED_ARTIFACTS.get(artifact_id)
            if expected is None:
                errors.append(f"{artifact_id} is not an approved externalized artifact")
            else:
                for field, expected_value in expected.items():
                    if artifact.get(field) != expected_value:
                        errors.append(f"{artifact_id} has unexpected {field}")
            continue

        _require_fields(errors, artifact_id, artifact, ("path",))
        if artifact.get("path"):
            paths.append(artifact["path"])

    for missing_id in sorted(set(REQUIRED_EXTERNALIZED_ARTIFACTS) - externalized_ids):
        errors.append(f"Manifest is missing externalized artifact: {missing_id}")
    for missing_domain in sorted(REQUIRED_DOMAINS - domains):
        errors.append(f"Manifest is missing domain: {missing_domain}")
    _validate_paths(errors, paths)


def _validate_workflow(errors: List[str]) -> None:
    workflow_path = REPO_ROOT / ".github/workflows/review-artifact-validation.yml"
    workflow = workflow_path.read_text(encoding="utf-8")
    for expected in (
        "scripts/validate_review_package.py",
        "docs/**",
        "ssot/**",
        "governance/**",
    ):
        if expected not in workflow:
            errors.append(f"Review artifact workflow is missing {expected}")


def validate_review_package() -> List[str]:
    """Return validation errors for the W000 review package."""

    errors: List[str] = []
    _validate_paths(
        errors,
        (
            "ssot/ssot_items.yaml",
            "ssot/contractual_gap_register.yaml",
            "ssot/review_artifact_manifest.yaml",
            "governance/review_gate_policy.yaml",
            "governance/pr_review_control.yaml",
            ".github/workflows/review-artifact-validation.yml",
        ),
    )
    if errors:
        return errors

    _validate_ssot(errors)
    _validate_gaps(errors)
    _validate_governance(errors)
    _validate_manifest(errors)
    _validate_workflow(errors)
    return errors


def main() -> int:
    """Run review package validation from the command line."""

    errors = validate_review_package()
    if errors:
        print("W000 review package validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print("W000 review package validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
