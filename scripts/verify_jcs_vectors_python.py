"""Run the frozen vectors against the upstream Python JCS implementation.

The implementation is checked out by CI at a pinned upstream commit.
This script is an interoperability test, not a production canonicalizer.
"""
import hashlib
import json
import math
from pathlib import Path

from org.webpki.json.Canonicalize import canonicalize


ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "tests" / "vectors" / "canonical-receipt-v1.json"
MAX_SAFE_INTEGER = 9007199254740991


def reject_constant(token):
    raise ValueError("non-JSON number: " + token)


def parse_integer(token):
    value = int(token)
    if abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("integer outside safe profile range")
    return value


def parse_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate member: " + key)
        result[key] = value
    return result


def reject_surrogates(value):
    if isinstance(value, str):
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
            raise ValueError("unpaired surrogate")
    elif isinstance(value, list):
        for item in value:
            reject_surrogates(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            reject_surrogates(key)
            reject_surrogates(item)


def strict_load(raw):
    text = raw.decode("utf-8", "strict")
    if text.startswith("\\ufeff"):
        raise ValueError("BOM rejected")
    value = json.loads(
        text,
        object_pairs_hook=unique_object,
        parse_int=parse_integer,
        parse_float=parse_float,
        parse_constant=reject_constant,
    )
    reject_surrogates(value)
    return value


def main():
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))
    prefix = bytes.fromhex(vectors["domain_prefix_utf8_hex"])
    ids = [item["id"] for item in vectors["golden_vectors"]]
    if len(ids) != len(set(ids)):
        raise AssertionError("duplicate golden vector id")

    for vector in vectors["golden_vectors"]:
        value = strict_load(vector["input_utf8"].encode("utf-8"))
        actual = canonicalize(value)
        expected = bytes.fromhex(vector["canonical_utf8_hex"])
        if actual != expected:
            raise AssertionError(
                "{}: Python JCS bytes differ: {}".format(vector["id"], actual.hex())
            )
        digest = hashlib.sha256(prefix + actual).hexdigest()
        if digest != vector["signing_input_sha256"]:
            raise AssertionError("{}: digest mismatch".format(vector["id"]))
    print("Python upstream JCS: {} golden vectors passed".format(len(ids)))


if __name__ == "__main__":
    main()
