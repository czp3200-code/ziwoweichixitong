"""Adversarial revocation scenarios using an explicitly in-memory test harness.

These tests exercise protocol expectations around the pure reference model. They
do NOT test durable storage, a production event bus, distributed consensus,
fencing, or an integrated Oracle Verdict commit path.
"""
from __future__ import annotations

from dataclasses import dataclass
import threading
import unittest

from src.core.oracle_revocation_model import (
    SnapshotRejected,
    StateTransitionError,
    RegistryState,
    apply_transition,
    compare_instance_to_authority,
    create_genesis,
    validate_snapshot_against_anchor,
)


@dataclass(frozen=True)
class _Event:
    event_id: str
    state: RegistryState


class _MemoryAuthority:
    """Test-only compare-and-swap authority; state exists only in this process."""

    def __init__(self, state: RegistryState):
        self.state = state
        self._lock = threading.Lock()

    def commit(self, expected_sequence: int, expected_digest: str,
               candidate: RegistryState) -> bool:
        with self._lock:
            if (self.state.sequence != expected_sequence
                    or self.state.digest != expected_digest):
                return False
            if (candidate.sequence != expected_sequence + 1
                    or candidate.previous_digest != expected_digest):
                return False
            self.state = candidate
            return True


class _MemoryIdempotentAuthority:
    """In-memory-only model of retrying an ambiguous commit with one request ID."""

    def __init__(self, state: RegistryState):
        self.state = state
        self._commits = {}
        self._lock = threading.Lock()

    def commit(self, idempotency_key: str, expected_sequence: int,
               expected_digest: str, candidate: RegistryState) -> RegistryState:
        with self._lock:
            request_fingerprint = (
                expected_sequence, expected_digest, candidate.digest
            )
            prior = self._commits.get(idempotency_key)
            if prior is not None:
                prior_fingerprint, prior_result = prior
                if prior_fingerprint != request_fingerprint:
                    raise StateTransitionError(
                        "idempotency key reused with different request"
                    )
                return prior_result

            if (self.state.sequence != expected_sequence
                    or self.state.digest != expected_digest):
                raise StateTransitionError("authority head changed")
            if (candidate.sequence != expected_sequence + 1
                    or candidate.previous_digest != expected_digest
                    or not candidate.integrity_ok()):
                raise StateTransitionError("candidate does not extend authority")

            self.state = candidate
            self._commits[idempotency_key] = (
                request_fingerprint, candidate
            )
            return candidate


class _MemoryConsumer:
    """Test-only contiguous event cursor; deliberately has no persistence."""

    def __init__(self, state: RegistryState):
        self.state = state
        self.event_ids = set()

    def apply(self, event: _Event) -> None:
        if event.event_id in self.event_ids:
            raise StateTransitionError("duplicate event")
        candidate = event.state
        if candidate.sequence != self.state.sequence + 1:
            raise StateTransitionError("event sequence gap or reordering")
        if candidate.previous_digest != self.state.digest:
            raise StateTransitionError("event previous digest mismatch")
        if not candidate.integrity_ok():
            raise StateTransitionError("event state integrity failure")
        self.state = candidate
        self.event_ids.add(event.event_id)


class RevocationAttackTests(unittest.TestCase):
    def setUp(self):
        self.genesis = create_genesis(
            "registry-attacks", {"key-A", "key-B", "key-C"}
        )

    def test_two_instances_revoke_different_keys_from_same_base(self):
        """Concurrent forks cannot both become the unique next authority state."""
        authority = _MemoryAuthority(self.genesis)
        barrier = threading.Barrier(2)
        results = {}
        candidates = {
            "instance-A": apply_transition(
                self.genesis, sequence=1,
                previous_digest=self.genesis.digest, revoke_ids={"key-A"},
            ),
            "instance-B": apply_transition(
                self.genesis, sequence=1,
                previous_digest=self.genesis.digest, revoke_ids={"key-B"},
            ),
        }

        def submit(name):
            barrier.wait()
            results[name] = authority.commit(
                self.genesis.sequence, self.genesis.digest, candidates[name]
            )

        threads = [
            threading.Thread(target=submit, args=("instance-A",)),
            threading.Thread(target=submit, args=("instance-B",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive(), "concurrent writer did not finish")

        self.assertEqual(sum(results.values()), 1)
        winner = next(name for name, accepted in results.items() if accepted)
        loser = "instance-B" if winner == "instance-A" else "instance-A"
        self.assertIn(
            "key-A" if winner == "instance-A" else "key-B",
            authority.state.revoked_ids,
        )
        self.assertFalse(results[loser])

        # The losing writer must re-read the authority and submit a new sequence.
        losing_key = "key-B" if loser == "instance-B" else "key-A"
        retry = apply_transition(
            authority.state, sequence=authority.state.sequence + 1,
            previous_digest=authority.state.digest, revoke_ids={losing_key},
        )
        self.assertTrue(authority.commit(
            authority.state.sequence, authority.state.digest, retry
        ))
        self.assertEqual(authority.state.revoked_ids, {"key-A", "key-B"})

    def test_same_sequence_conflict_is_not_resolved_by_last_writer_wins(self):
        left = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )
        right = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-B"},
        )
        self.assertNotEqual(left.digest, right.digest)
        with self.assertRaisesRegex(SnapshotRejected, "split-view"):
            validate_snapshot_against_anchor(
                right, anchor_sequence=left.sequence, anchor_digest=left.digest,
            )

    def test_lost_and_out_of_order_events_do_not_advance_cursor(self):
        state_1 = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )
        state_2 = apply_transition(
            state_1, sequence=2, previous_digest=state_1.digest,
            revoke_ids={"key-B"},
        )
        event_1 = _Event("event-1", state_1)
        event_2 = _Event("event-2", state_2)

        # Loss: consumer receives sequence 2 while still at sequence 0.
        lost_consumer = _MemoryConsumer(self.genesis)
        with self.assertRaisesRegex(StateTransitionError, "gap or reordering"):
            lost_consumer.apply(event_2)
        self.assertEqual(lost_consumer.state, self.genesis)

        # Reordering: sequence 2 arrives before sequence 1.
        reordered_consumer = _MemoryConsumer(self.genesis)
        with self.assertRaisesRegex(StateTransitionError, "gap or reordering"):
            reordered_consumer.apply(event_2)
        reordered_consumer.apply(event_1)
        reordered_consumer.apply(event_2)
        self.assertEqual(reordered_consumer.state, state_2)

        # Replay: a duplicate event cannot move the cursor or alter state.
        with self.assertRaisesRegex(StateTransitionError, "duplicate"):
            reordered_consumer.apply(event_2)
        self.assertEqual(reordered_consumer.state, state_2)

    def test_commit_ack_lost_retry_returns_same_idempotent_result(self):
        """A retry after an ambiguous ACK must not allocate a second sequence."""
        authority = _MemoryIdempotentAuthority(self.genesis)
        candidate = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )

        committed_but_ack_lost = authority.commit(
            "request-unique-1", self.genesis.sequence, self.genesis.digest,
            candidate,
        )
        # The caller simulates losing the response and retries the same request.
        retried = authority.commit(
            "request-unique-1", self.genesis.sequence, self.genesis.digest,
            candidate,
        )
        self.assertEqual(committed_but_ack_lost, retried)
        self.assertEqual(authority.state.sequence, 1)
        self.assertEqual(authority.state.revoked_ids, {"key-A"})

    def test_idempotency_key_cannot_be_reused_for_different_transition(self):
        authority = _MemoryIdempotentAuthority(self.genesis)
        first = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )
        authority.commit(
            "request-unique-2", self.genesis.sequence, self.genesis.digest, first
        )
        conflicting = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-B"},
        )
        with self.assertRaisesRegex(StateTransitionError, "reused"):
            authority.commit(
                "request-unique-2", self.genesis.sequence, self.genesis.digest,
                conflicting,
            )

    def test_restored_old_instance_and_cache_cannot_claim_current_match(self):
        current = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )
        restored_old_instance = self.genesis
        restored_old_cache = self.genesis
        self.assertEqual(
            compare_instance_to_authority(restored_old_instance, current),
            "UNKNOWN_STALE_HIGH_WATERMARK",
        )
        with self.assertRaisesRegex(SnapshotRejected, "behind"):
            validate_snapshot_against_anchor(
                restored_old_cache, anchor_sequence=current.sequence,
                anchor_digest=current.digest,
            )

    def test_revocation_between_initial_check_and_final_verdict_recheck(self):
        # Initial preflight is current; a revocation commits before finalization.
        self.assertEqual(
            compare_instance_to_authority(self.genesis, self.genesis),
            "CURRENT_MODEL_MATCH",
        )
        committed_revocation = apply_transition(
            self.genesis, sequence=1, previous_digest=self.genesis.digest,
            revoke_ids={"key-A"},
        )
        # Final recheck must not reuse the earlier preflight result.
        self.assertEqual(
            compare_instance_to_authority(self.genesis, committed_revocation),
            "UNKNOWN_STALE_HIGH_WATERMARK",
        )
        self.assertEqual(
            compare_instance_to_authority(
                committed_revocation, committed_revocation,
                authority_reachable=False,
            ),
            "UNKNOWN_AUTHORITY_UNAVAILABLE",
        )


if __name__ == "__main__":
    unittest.main()
