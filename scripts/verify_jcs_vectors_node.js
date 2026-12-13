"use strict";

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const canonicalize = require("../.ci/jcs-node/node_modules/canonicalize").default;

const root = path.resolve(__dirname, "..");
const vectors = JSON.parse(
  fs.readFileSync(path.join(root, "tests/vectors/canonical-receipt-v1.json"), "utf8")
);
const prefix = Buffer.from(vectors.domain_prefix_utf8_hex, "hex");
const ids = vectors.golden_vectors.map((v) => v.id);
if (new Set(ids).size !== ids.length) {
  throw new Error("duplicate golden vector id");
}

for (const vector of vectors.golden_vectors) {
  const value = JSON.parse(vector.input_utf8);
  const canonical = canonicalize(value);
  const bytes = Buffer.from(canonical, "utf8");
  const expected = Buffer.from(vector.canonical_utf8_hex, "hex");
  if (!bytes.equals(expected)) {
    throw new Error(vector.id + ": Node JCS bytes differ: " + bytes.toString("hex"));
  }
  const digest = crypto
    .createHash("sha256")
    .update(prefix)
    .update(bytes)
    .digest("hex");
  if (digest !== vector.signing_input_sha256) {
    throw new Error(vector.id + ": digest mismatch");
  }
}
process.stdout.write("Node canonicalize: " + ids.length + " golden vectors passed\n");
