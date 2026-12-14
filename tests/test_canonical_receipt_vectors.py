"""Structural and raw-parser checks for the proposed Canonical Receipt vectors.

These tests do not implement JCS and do not claim RFC 8785 conformance.
"""
import hashlib
import json
import math
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VECTOR_PATH = ROOT / "tests" / "vectors" / "canonical-receipt-v1.json"
MAX_SAFE_INTEGER = 9007199254740991


def _reject_constant(token):
    raise ValueError("non-JSON numeric constant: " + token)


def _parse_profile_integer(token):
    value = int(token)
    if abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("integer outside profile safe range")
    return value


def _parse_finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object member: " + key)
        result[key] = value
    return result


def _reject_surrogates(value):
    if isinstance(value, str):
        if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise ValueError("unpaired surrogate")
    elif isinstance(value, list):
        for item in value:
            _reject_surrogates(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _reject_surrogates(key)
            _reject_surrogates(item)


def _enforce_max_nesting_depth(text, max_depth=256):
    """Keep Python and Node raw-parser profile limits aligned."""
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > max_depth:
                raise ValueError("JSON nesting limit exceeded")
        elif char in "]}":
            depth -= 1

def strict_profile_loads(raw):
    """Parse raw UTF-8 JSON while enforcing the proposal's parser boundaries."""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="strict")
    else:
        text = raw
    if text.startswith("\ufeff"):
        raise ValueError("UTF-8 BOM is not permitted")
    _enforce_max_nesting_depth(text)
    value = json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_int=_parse_profile_integer,
        parse_float=_parse_finite_float,
        parse_constant=_reject_constant,
    )
    _reject_surrogates(value)
    return value


class CanonicalReceiptVectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))
        cls.domain_prefix = bytes.fromhex(cls.vectors["domain_prefix_utf8_hex"])

    def test_golden_vector_ids_are_unique(self):
        ids = [item["id"] for item in self.vectors["golden_vectors"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_golden_canonical_bytes_and_domain_digests_are_self_consistent(self):
        for vector in self.vectors["golden_vectors"]:
            with self.subTest(vector=vector["id"]):
                canonical = vector["canonical_utf8"].encode("utf-8", errors="strict")
                self.assertEqual(canonical.hex(), vector["canonical_utf8_hex"])
                expected = hashlib.sha256(self.domain_prefix + canonical).hexdigest()
                self.assertEqual(expected, vector["signing_input_sha256"])

    def test_negative_vectors_reject_at_raw_parser_boundary(self):
        by_id = {item["id"]: item for item in self.vectors["negative_vectors"]}
        parser_cases = (
            "N-001-duplicate-key-same-value",
            "N-002-duplicate-key-different-value",
            "N-003-unsafe-integer",
            "N-004-nan",
            "N-005-positive-infinity",
            "N-008-unpaired-surrogate",
            "N-009-duplicate-key-escaped-equivalent",
            "N-010-excessive-nesting",
        )
        for vector_id in parser_cases:
            with self.subTest(vector=vector_id):
                item = by_id[vector_id]
                if "input_utf8_hex" in item:
                    raw = bytes.fromhex(item["input_utf8_hex"])
                else:
                    raw = item["input_utf8"].encode("utf-8")
                with self.assertRaises((ValueError, UnicodeError)):
                    strict_profile_loads(raw)

    def test_maximum_allowed_nesting_depth_is_accepted(self):
        value = strict_profile_loads("[" * 256 + "0" + "]" * 256)
        self.assertEqual(len(value), 1)
    def test_nesting_scanner_ignores_brackets_inside_escaped_strings(self):
        payload = "[" * 300 + "\\\" ] { }"
        raw = json.dumps({"s": payload})
        parsed = strict_profile_loads(raw)
        self.assertEqual(parsed["s"], payload)

    def test_invalid_utf8_vector_rejects_before_json_parse(self):
        item = next(
            item for item in self.vectors["negative_vectors"]
            if item["id"] == "N-007-invalid-utf8"
        )
        with self.assertRaises(UnicodeDecodeError):
            strict_profile_loads(bytes.fromhex(item["input_utf8_hex"]))

    def test_utf8_bom_is_rejected(self):
        with self.assertRaises(ValueError):
            strict_profile_loads(b"\xef\xbb\xbf{\"a\":1}")
        with self.assertRaises(ValueError):
            strict_profile_loads("\ufeff{\"a\":1}")

    def test_unknown_member_vector_is_not_misclassified_as_parser_rejection(self):
        item = next(
            item for item in self.vectors["negative_vectors"]
            if item["id"] == "N-006-unknown-member"
        )
        # JSON parsing alone accepts this. Closed-schema validation is a
        # separate protocol layer and is intentionally not claimed here.
        self.assertEqual(
            strict_profile_loads(item["input_utf8"]),
            {"receipt_schema_version": 1, "unexpected": True},
        )


if __name__ == "__main__":
    unittest.main()
