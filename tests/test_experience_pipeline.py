import tempfile
import unittest
from pathlib import Path

from src.core.evolution_store import EvolutionStore, VersionConflict
from src.core.experience_pipeline import (
    ExperienceValidationError,
    capture_experience,
    propose_skill_candidate,
    record_validation_claim,
)


class ExperiencePipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvolutionStore(Path(self.temp.name) / "evolution")

    def capture(self, **overrides):
        values = {
            "source_type": "successful_task",
            "source_ref": "task-run:run-17",
            "task": "Recover a failed local build",
            "environment": {"os": "linux", "python": "3.11"},
            "prerequisites": ["repository checked out"],
            "steps": ["inspect error", "apply minimal fix", "rerun tests"],
            "outcome": "success",
            "failed_attempts": [{"attempt": "clean rebuild", "result": "dependency timeout"}],
            "evidence_refs": ["ci://run/17", "log://run/17"],
            "applicability": ["same repository and toolchain"],
            "exclusions": ["different major toolchain"],
        }
        values.update(overrides)
        return capture_experience(self.store, **values)

    def candidate(self, experience_id, evidence_refs=None):
        if evidence_refs is None:
            evidence_refs = ["review://candidate/1"]
        return propose_skill_candidate(
            self.store,
            experience_id=experience_id,
            skill_name="Diagnose local build failure",
            problem="A local build fails with an unclear error",
            preconditions=["repository checked out"],
            steps=["capture exact error", "inspect dependency state", "rerun focused tests"],
            failure_modes=["network dependency unavailable"],
            evidence_refs=evidence_refs,
            applicability=["same repository"],
            exclusions=["production deployment"],
        )

    def test_capture_preserves_source_and_context(self):
        saved = self.capture()
        loaded = self.store.load_asset(saved["experience_id"])
        payload = loaded["payload"]
        self.assertEqual(payload["source_ref"], "task-run:run-17")
        self.assertEqual(payload["source_type"], "successful_task")
        self.assertEqual(payload["failed_attempts"][0]["result"], "dependency timeout")
        self.assertIn("ci://run/17", payload["evidence_refs"])

    def test_experience_is_saved_as_its_own_immutable_asset(self):
        saved = self.capture()
        self.assertEqual(saved["version"], 1)
        self.assertEqual(self.store.list_versions(saved["experience_id"])[0]["version"], 1)

    def test_candidate_retains_experience_lineage_and_evidence(self):
        experience = self.capture()
        candidate = self.candidate(experience["experience_id"])
        payload = self.store.load_asset(candidate["candidate_id"])["payload"]
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["source_experience_ids"], [experience["experience_id"]])
        self.assertEqual(payload["source_evidence_refs"], ["ci://run/17", "log://run/17"])
        self.assertIn("review://candidate/1", payload["evidence_refs"])
        self.assertEqual(payload["approval_state"], "not_requested")
        self.assertEqual(payload["publication_state"], "unpublished")

    def test_failure_only_experience_cannot_become_candidate(self):
        experience = self.capture(outcome="failure")
        with self.assertRaises(ExperienceValidationError):
            self.candidate(experience["experience_id"])

    def test_candidate_without_source_or_new_evidence_is_rejected(self):
        experience = self.capture(evidence_refs=[])
        with self.assertRaises(ExperienceValidationError):
            self.candidate(experience["experience_id"], evidence_refs=[])

    def test_invalid_source_type_is_rejected(self):
        with self.assertRaises(ExperienceValidationError):
            self.capture(source_type="untrusted_import")

    def test_invalid_steps_are_rejected(self):
        with self.assertRaises(ExperienceValidationError):
            self.capture(steps=[])

    def test_pass_claim_without_tests_or_evidence_becomes_unknown(self):
        experience = self.capture()
        candidate = self.candidate(experience["experience_id"])
        saved = record_validation_claim(
            self.store,
            candidate_id=candidate["candidate_id"],
            expected_version=1,
            claimed_result="pass",
            test_ids=[],
            evidence_refs=[],
            summary="Claimed pass without reproducible evidence",
        )
        payload = self.store.load_asset(candidate["candidate_id"])["payload"]
        self.assertEqual(saved["version"], 2)
        self.assertEqual(payload["validation_state"], "claim_unknown")
        self.assertFalse(payload["validation_report"]["authenticated"])
        self.assertEqual(payload["approval_state"], "not_requested")
        self.assertEqual(payload["publication_state"], "unpublished")

    def test_pass_claim_with_evidence_is_not_trusted_validation(self):
        experience = self.capture()
        candidate = self.candidate(experience["experience_id"])
        record_validation_claim(
            self.store,
            candidate_id=candidate["candidate_id"],
            expected_version=1,
            claimed_result="pass",
            test_ids=["repro-01", "regression-02"],
            evidence_refs=["ci://validation/5"],
            summary="Caller reports both cases passed",
        )
        payload = self.store.load_asset(candidate["candidate_id"])["payload"]
        self.assertEqual(payload["validation_state"], "claim_pass")
        self.assertFalse(payload["validation_report"]["authenticated"])
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["approval_state"], "not_requested")
        self.assertEqual(payload["publication_state"], "unpublished")

    def test_failed_claim_remains_a_claim_not_a_trusted_verdict(self):
        experience = self.capture()
        candidate = self.candidate(experience["experience_id"])
        record_validation_claim(
            self.store,
            candidate_id=candidate["candidate_id"],
            expected_version=1,
            claimed_result="fail",
            test_ids=["repro-03"],
            evidence_refs=["ci://validation/6"],
            summary="Regression observed",
        )
        payload = self.store.load_asset(candidate["candidate_id"])["payload"]
        self.assertEqual(payload["validation_state"], "claim_fail")
        self.assertFalse(payload["validation_report"]["authenticated"])

    def test_stale_candidate_version_cannot_overwrite_newer_report(self):
        experience = self.capture()
        candidate = self.candidate(experience["experience_id"])
        record_validation_claim(
            self.store,
            candidate_id=candidate["candidate_id"],
            expected_version=1,
            claimed_result="unknown",
            test_ids=[],
            evidence_refs=[],
            summary="Insufficient evidence",
        )
        with self.assertRaises(VersionConflict):
            record_validation_claim(
                self.store,
                candidate_id=candidate["candidate_id"],
                expected_version=1,
                claimed_result="pass",
                test_ids=["test-1"],
                evidence_refs=["evidence-1"],
                summary="Stale update",
            )


if __name__ == "__main__":
    unittest.main()
