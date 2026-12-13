"""I3-C3: independently fetched GitHub run/artifact binding checks."""
import unittest

from scripts.create_i3_run_evidence import BindingStatus, assess_run_binding


class RunEvidenceBindingTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "schema_version": "1.0",
            "identity": {
                "repository": "czp3200-code/ziwoweichixitong",
                "workflow_path": ".github/workflows/i3-oracle-tests.yml",
                "workflow_id": 452193997,
                "run_id": 12345,
                "run_attempt": 2,
                "run_number": 97,
                "head_sha": "a" * 40,
            },
            "artifact": {
                "id": 555,
                "name": "i3-evidence-payload-ubuntu-latest",
                "digest": "sha256:" + "b" * 64,
            },
            "payload": {"name": "i3-evidence-payload.zip", "sha256": "c" * 64},
        }
        self.run = {
            "id": 12345, "run_attempt": 2, "run_number": 97,
            "head_sha": "a" * 40,
            "path": ".github/workflows/i3-oracle-tests.yml",
            "workflow_id": 452193997,
            "repository": {"id": 1492067656, "full_name": "czp3200-code/ziwoweichixitong"},
        }
        self.artifact = {
            "id": 555, "name": "i3-evidence-payload-ubuntu-latest",
            "digest": "sha256:" + "b" * 64,
            "workflow_run": {
                "id": 12345, "head_sha": "a" * 40,
                "repository_id": 1492067656, "head_repository_id": 1492067656,
            },
        }

    def assess(self, verified=True):
        return assess_run_binding(
            self.manifest, self.run, self.artifact,
            expected_repository="czp3200-code/ziwoweichixitong",
            expected_workflow_path=".github/workflows/i3-oracle-tests.yml",
            attestation_verified=verified,
        )

    def test_exact_run_attempt_commit_and_artifact_bind(self):
        self.assertIs(self.assess(), BindingStatus.BOUND)

    def test_unverified_or_missing_signature_stays_unknown(self):
        self.assertIs(self.assess(False), BindingStatus.UNKNOWN)

    def test_run_id_replay_rejected(self):
        self.run["id"] += 1
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_attempt_mismatch_rejected(self):
        self.run["run_attempt"] = 1
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_commit_mismatch_rejected(self):
        self.run["head_sha"] = "d" * 40
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_repository_mismatch_rejected(self):
        self.run["repository"]["full_name"] = "attacker/fork"
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_workflow_path_mismatch_rejected(self):
        self.run["path"] = ".github/workflows/other.yml"
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_artifact_digest_tamper_rejected(self):
        self.artifact["digest"] = "sha256:" + "e" * 64
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_artifact_id_mismatch_rejected(self):
        self.artifact["id"] = 556
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_missing_api_fields_stay_unknown(self):
        del self.run["run_attempt"]
        self.assertIs(self.assess(), BindingStatus.UNKNOWN)

    def test_malformed_payload_digest_rejected(self):
        self.manifest["payload"]["sha256"] = "not-a-digest"
        self.assertIs(self.assess(), BindingStatus.REJECTED)

    def test_wrong_schema_rejected(self):
        self.manifest["schema_version"] = "999"
        self.assertIs(self.assess(), BindingStatus.REJECTED)


if __name__ == "__main__":
    unittest.main()
