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

// Parse original UTF-8 bytes before JSON.parse can erase duplicate-member
// information. This is a profile-boundary checker, not a general JSON library.
function strictParseRawJson(raw) {
  const bytes = Buffer.isBuffer(raw) ? raw : Buffer.from(raw);
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    throw new Error("UTF-8 BOM rejected");
  }
  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  let offset = 0;

  function whitespace() {
    while (offset < text.length && /[\t\n\r ]/.test(text[offset])) offset += 1;
  }

  function scalarString(value) {
    for (let i = 0; i < value.length; i += 1) {
      const unit = value.charCodeAt(i);
      if (unit >= 0xd800 && unit <= 0xdbff) {
        const next = value.charCodeAt(i + 1);
        if (!(next >= 0xdc00 && next <= 0xdfff)) throw new Error("unpaired high surrogate");
        i += 1;
      } else if (unit >= 0xdc00 && unit <= 0xdfff) {
        throw new Error("unpaired low surrogate");
      }
    }
  }

  function stringToken() {
    const start = offset;
    if (text[offset] !== '"') throw new Error("expected JSON string");
    offset += 1;
    let escaped = false;
    while (offset < text.length) {
      const ch = text[offset++];
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') {
        const decoded = JSON.parse(text.slice(start, offset));
        scalarString(decoded);
        return decoded;
      } else if (ch.charCodeAt(0) < 0x20) throw new Error("unescaped control character");
    }
    throw new Error("unterminated JSON string");
  }

  function value(depth) {
    if (depth > 256) throw new Error("JSON nesting limit exceeded");
    whitespace();
    const ch = text[offset];
    if (ch === "{") {
      offset += 1;
      whitespace();
      const keys = new Set();
      if (text[offset] === "}") { offset += 1; return; }
      while (true) {
        whitespace();
        const key = stringToken();
        if (keys.has(key)) throw new Error("duplicate object member");
        keys.add(key);
        whitespace();
        if (text[offset] !== ":") throw new Error("expected colon");
        offset += 1;
        value(depth + 1);
        whitespace();
        if (text[offset] === "}") { offset += 1; return; }
        if (text[offset] !== ",") throw new Error("expected object comma");
        offset += 1;
      }
    }
    if (ch === "[") {
      offset += 1;
      whitespace();
      if (text[offset] === "]") { offset += 1; return; }
      while (true) {
        value(depth + 1);
        whitespace();
        if (text[offset] === "]") { offset += 1; return; }
        if (text[offset] !== ",") throw new Error("expected array comma");
        offset += 1;
      }
    }
    if (ch === '"') { stringToken(); return; }
    const rest = text.slice(offset);
    for (const literal of ["true", "false", "null"]) {
      if (rest.startsWith(literal)) { offset += literal.length; return; }
    }
    const number = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/.exec(rest);
    if (number) {
      const token = number[0];
      const numeric = Number(token);
      if (!Number.isFinite(numeric)) throw new Error("non-finite number");
      if (!/[.eE]/.test(token) && !Number.isSafeInteger(numeric)) {
        throw new Error("integer outside safe profile range");
      }
      offset += token.length;
      return;
    }
    throw new Error("invalid JSON value");
  }

  value(0);
  whitespace();
  if (offset !== text.length) throw new Error("trailing JSON data");
  return JSON.parse(text);
}
const ids = vectors.golden_vectors.map((v) => v.id);
if (new Set(ids).size !== ids.length) {
  throw new Error("duplicate golden vector id");
}

for (const vector of vectors.golden_vectors) {
  const value = strictParseRawJson(Buffer.from(vector.input_utf8, "utf8"));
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
for (const vector of vectors.negative_vectors) {
  if (vector.id === "N-006-unknown-member") continue;
  const raw = vector.input_utf8_hex
    ? Buffer.from(vector.input_utf8_hex, "hex")
    : Buffer.from(vector.input_utf8, "utf8");
  let rejected = false;
  try { strictParseRawJson(raw); } catch (_) { rejected = true; }
  if (!rejected) throw new Error(vector.id + ": strict raw parser accepted negative vector");
}
let bomRejected = false;
try {
  strictParseRawJson(Buffer.from([0xef, 0xbb, 0xbf, 0x7b, 0x7d]));
} catch (_) { bomRejected = true; }
if (!bomRejected) throw new Error("UTF-8 BOM: strict raw parser accepted BOM");
process.stdout.write("Node canonicalize: " + ids.length + " golden vectors and raw negative vectors passed\n");
