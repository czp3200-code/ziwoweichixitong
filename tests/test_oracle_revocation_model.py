"""Adversarial tests for the non-production revocation state model."""
import unittest
from dataclasses import replace

from src.core.oracle_revocation_model import (
    SnapshotRejected,
    StateTransitionError,
    apply_transition,
    compare_instance_to_authority,
    create_genesis,
    validate_snapshot_against_anchor,
)


class RevocationModelTests(unittest.TestCase):
    def setUp(self):
        self.genesis = create_genesis("registry-A", {"key-lifecycle-1", "key-lifecycle-2"})
        self.revoked = apply_transition(
            self.genesis,
            sequence=1,
            previous_digest=self.genesis.digest,
            revoke_ids={"key-lifecycle-1"},
        )

    def test_genesis_integrity_and_identity_sets(self):
        self.assertTrue(self.genesis.integrity_ok())
        self.assertEqual(self.genesis.active_ids, self.genesis.seen_ids)
        self.assertFalse(self.genesis.revoked_ids)

    def test_revocation_creates_permanent_tombstone(self):
        self.assertIn("key-lifecycle-1", self.revoked.revoked_ids)
        self.assertNotIn("key-lifecycle-1", self.revoked.active_ids)
        self.assertIn("key-lifecycle-1", self.revoked.seen_ids)

    def test_revoked_lifecycle_identity_cannot_be_reactivated(self):
        with self.assertRaisesRegex(StateTransitionError, "cannot be reactivated"):
            apply_transition(
                self.revoked, sequence=2, previous_digest=self.revoked.digest,
                activate_ids={"key-lifecycle-1"},
            )

    def test_new_key_requires_new_lifecycle_identity(self):
        next_state = apply_transition(
            self.revoked, sequence=2, previous_digest=self.revoked.digest,
            activate_ids={"key-lifecycle-3"},
        )
        self.assertIn("key-lifecycle-1", next_state.revoked_ids)
        self.assertIn("key-lifecycle-3", next_state.active_ids)

    def test_tombstones_are_monotonic(self):
        next_state = apply_transition(
            self.revoked, sequence=2, previous_digest=self.revoked.digest,
            revoke_ids={"key-lifecycle-2"},
        )
        self.assertTrue(self.revoked.revoked_ids.issubset(next_state.revoked_ids))

    def test_sequence_must_advance_exactly_one(self):
        with self.assertRaisesRegex(StateTransitionError, "exactly one"):
            apply_transition(
                self.revoked, sequence=3, previous_digest=self.revoked.digest,
            )

    def test_previous_digest_must_match(self):
        with self.assertRaisesRegex(StateTransitionError, "does not match"):
            apply_transition(
                self.revoked, sequence=2, previous_digest="0" * 64,
            )

    def test_only_active_identity_can_be_revoked(self):
        with self.assertRaisesRegex(StateTransitionError, "currently active"):
            apply_transition(
                self.revoked, sequence=2, previous_digest=self.revoked.digest,
                revoke_ids={"key-lifecycle-1"},
            )

    def test_old_valid_snapshot_cannot_rollback_anchor(self):
        with self.assertRaisesRegex(SnapshotRejected, "behind"):
            validate_snapshot_against_anchor(
                self.genesis, anchor_sequence=1, anchor_digest=self.revoked.digest,
            )

    def test_same_sequence_different_digest_is_split_view(self):
        fork = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-lifecycle-2"},
        )
        with self.assertRaisesRegex(SnapshotRejected, "split-view"):
            validate_snapshot_against_anchor(
                fork, anchor_sequence=1, anchor_digest=self.revoked.digest,
            )

    def test_forward_snapshot_requires_continuity_proof(self):
        future = apply_transition(
            self.revoked, sequence=2, previous_digest=self.revoked.digest,
            activate_ids={"key-lifecycle-3"},
        )
        with self.assertRaisesRegex(SnapshotRejected, "continuity proof"):
            validate_snapshot_against_anchor(
                future, anchor_sequence=1, anchor_digest=self.revoked.digest,
            )

    def test_modified_snapshot_fails_integrity(self):
        tampered = replace(self.revoked, active_ids=frozenset({"key-lifecycle-1"}))
        with self.assertRaisesRegex(SnapshotRejected, "integrity"):
            validate_snapshot_against_anchor(
                tampered, anchor_sequence=1, anchor_digest=self.revoked.digest,
            )

    def test_partitioned_instance_cannot_claim_current_match(self):
        self.assertEqual(
            compare_instance_to_authority(
                self.genesis, self.revoked, authority_reachable=True,
            ),
            "UNKNOWN_STALE_HIGH_WATERMARK",
        )

    def test_unreachable_authority_is_unknown(self):
        self.assertEqual(
            compare_instance_to_authority(
                self.revoked, self.revoked, authority_reachable=False,
            ),
            "UNKNOWN_AUTHORITY_UNAVAILABLE",
        )

    def test_same_sequence_different_instance_digest_is_split_view(self):
        fork = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-lifecycle-2"},
        )
        self.assertEqual(compare_instance_to_authority(fork, self.revoked), "SPLIT_VIEW")

    def test_exact_same_state_is_only_a_model_match(self):
        self.assertEqual(
            compare_instance_to_authority(self.revoked, self.revoked),
            "CURRENT_MODEL_MATCH",
        )


if __name__ == "__main__":
    unittest.main()
