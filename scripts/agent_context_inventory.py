#!/usr/bin/env python3
"""Inventory committed agent-facing files without duplicating their private text.

Classification is deliberately conservative: automatic candidates are NOT a
semantic review and cannot authorize deletion. Reviewed claim records carry
source spans, evidence, and a precise limit on what has been established.
"""

from __future__ import annotations

import argparse
import ast
import bisect
import collections
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess

try:
    from scripts.agent_context_artifacts import exists, read_json, write_json
except ModuleNotFoundError as error:
    if error.name != 'scripts':
        raise
    from agent_context_artifacts import exists, read_json, write_json


ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".md", ".mdc", ".rst", ".txt"}
RULE_NAMES = {".cursorrules", ".clinerules", ".windsurfrules"}
CATEGORIES = {"restates_code_or_types", "mechanically_enforceable", "irreducible_judgment"}
ADDITIONAL_SURFACES = {
    "openclaw/plugins/reachy-continuity/src/index.ts": "known_prompt_source",
    "openclaw/plugins/reachy-continuity/dist/index.js": "generated_prompt_duplicate",
    "openclaw/plugins/reachy-continuity/dist/index.js.map": "generated_source_map_metadata_only",
    "openclaw/bin/security-advisory-collector.py": "reported_prompt_builder_metadata_only",
    "openclaw/bin/morning-briefing-actions.py": "reported_helper_metadata_only",
    "openclaw/bin/julia-morning-briefing-data.py": "reported_helper_metadata_only",
    "openclaw/bin/dylan-morning-briefing-data.py": "reported_helper_metadata_only",
}


def inventory_kind(path: str) -> str | None:
    file = Path(path)
    parts = file.parts
    if path.startswith("audit/agent-context/"):
        return None  # The measurement must not count its own generated output.
    if path.startswith(".claude/hooks/"):
        return "agent_hook"
    if file.name == "openai.yaml" and "agents" in parts:
        return "agent_configuration"
    if (path.startswith(".codex/") and file.suffix == ".toml"
            or path == ".claude/settings.json"
            or path == "openclaw/openclaw.json"
            or path.startswith("openclaw/cron/") and file.suffix == ".json"):
        return "agent_configuration"
    if file.name in RULE_NAMES or file.suffix in {".rules", ".mdc"}:
        return "rule"
    if "skills" in parts or "templates" in parts and file.name == "SKILL.md":
        return "skill_text" if file.suffix in TEXT_SUFFIXES else "skill_resource"
    if file.suffix in TEXT_SUFFIXES:
        if file.name.casefold() in {"agents.md", "agents.override.md", "claude.md"}:
            return "instruction"
        if "rules" in parts:
            return "rule"
        if "commands" in parts:
            return "command_prompt"
        return "document"
    if any(part in {".cursor", ".windsurf"} for part in parts):
        return "rule_resource"
    return None


def is_sensitive(path: str) -> bool:
    file = Path(path)
    return file.name.casefold() in {"memory.md", "user.md", "identity.md"} or "memory" in file.parts


def tree(ref: str) -> list[dict]:
    result = subprocess.run(
        ["git", "ls-tree", "-rzl", ref], cwd=ROOT, check=True, capture_output=True
    )
    records = []
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        metadata, path_raw = raw.split(b"\t", 1)
        mode, object_type, oid, size = metadata.decode().split()
        path = path_raw.decode()
        kind = inventory_kind(path)
        if kind and object_type == "blob":
            records.append({"path": path, "bytes": int(size), "kind": kind,
                            "git_blob": oid, "mode": mode,
                            "sensitive_metadata_only": is_sensitive(path)})
    return sorted(records, key=lambda item: item["path"])


def read_blobs(records: list[dict]) -> dict[str, bytes]:
    # Do not even request personal-memory blobs. Git tree metadata supplies size.
    selected = [r for r in records if not r["sensitive_metadata_only"] and r["mode"] != "120000"
                and r["kind"] not in {"skill_resource", "rule_resource"}]
    request = "".join(r["git_blob"] + "\n" for r in selected).encode()
    result = subprocess.run(["git", "cat-file", "--batch"], input=request,
                            capture_output=True, check=True, cwd=ROOT).stdout
    cursor = 0
    blobs = {}
    for record in selected:
        end = result.index(b"\n", cursor)
        oid, object_type, size = result[cursor:end].decode().split()
        assert oid == record["git_blob"] and object_type == "blob"
        cursor = end + 1
        blobs[record["path"]] = result[cursor:cursor + int(size)]
        cursor += int(size) + 1
    assert cursor == len(result)
    return blobs


def segments(content: str):
    """Yield source spans; fences/frontmatter/headings stay explicitly nonclaims."""
    lines = content.splitlines(keepends=True)
    starts = []
    offset = 0
    for line in lines:
        starts.append(offset)
        offset += len(line)
    index = 0
    while index < len(lines):
        start = index
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue
        if index == 0 and stripped == "---":
            index += 1
            while index < len(lines) and lines[index].strip() != "---":
                index += 1
            index = min(index + 1, len(lines))
            kind = "frontmatter"
        elif re.match(r"^\s*(`{3,}|~{3,})", lines[index]):
            marker = re.match(r"^\s*(`{3,}|~{3,})", lines[index]).group(1)
            index += 1
            while index < len(lines) and not re.match(r"^\s*" + re.escape(marker) + r"\s*$", lines[index]):
                index += 1
            index = min(index + 1, len(lines))
            kind = "code_or_example"
        elif stripped.startswith("#") or re.fullmatch(r"[-=_*]{3,}", stripped):
            index += 1
            kind = "heading_or_separator"
        else:
            index += 1
            while index < len(lines) and lines[index].strip() and not re.match(
                r"^\s*(?:[-*+] |\d+\. |#{1,6} |`{3,}|~{3,}|\|)", lines[index]
            ):
                index += 1
            kind = "claim_candidate"
        end_offset = starts[index] if index < len(lines) else len(content)
        block = content[starts[start]:end_offset]
        if kind != "claim_candidate":
            yield start + 1, index, kind, block
            continue
        # Sentence candidates, not a promise that a compound claim is atomic.
        for match in re.finditer(r".+?(?:[.!?](?=\s+[A-Z])|\Z)", block, re.S):
            if not match.group().strip():
                continue
            first = starts[start] + match.start()
            last = starts[start] + match.end() - 1
            span_kind = "list_marker" if re.fullmatch(r"\s*\d+\.\s*", match.group()) else kind
            yield bisect.bisect_right(starts, first), bisect.bisect_right(starts, last), span_kind, match.group()


def candidate_classification(text: str) -> tuple[str | None, str]:
    # No heuristic can establish that code actually implements a claim.
    if re.search(r"\b(?:must|require[ds]?|never|do not|only|exactly|limit|validate|reject|timeout|atomic|idempotent)\b", text, re.I):
        return "mechanically_enforceable", "lexical_candidate_only; enforcement and mixed clauses require review"
    if re.search(r"\b(?:prefer|appropriate|judgment|ambigu|when needed|when practical|trade.?off|meaningful)\b", text, re.I):
        return "irreducible_judgment", "lexical_candidate_only; reducibility requires review"
    return None, "unreviewed; may be a factual claim, example, historical record, or mixed instruction"


def embedded_fields(path: str, content: str) -> list[dict]:
    """Locate known prompt surfaces, without emitting values or account data."""
    fields = []

    def add(location, text, kind):
        fields.append({"path": path, "field": location, "kind": kind,
                       "utf8_bytes": len(text.encode()),
                       "sha256": hashlib.sha256(text.encode()).hexdigest(),
                       "review_status": "metadata_only_not_semantically_reviewed"})

    def walk(value, location="$", parent_key=""):
        if isinstance(value, dict):
            for key, item in value.items():
                field = location + "." + key
                if isinstance(item, str) and (
                    key in {"prompt", "systemPrompt", "system_prompt", "instructions", "developer_instructions"}
                    or parent_key == "payload" and key in {"message", "text"}
                ):
                    add(field, item, "embedded_prompt")
                else:
                    walk(item, field, key)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{location}[{index}]", parent_key)

    if path.endswith(".json"):
        walk(json.loads(content))
    elif path.endswith("/agents/openai.yaml"):
        for match in re.finditer(r"(?m)^\s*(display_name|short_description|default_prompt):\s*([^\n]+)$", content):
            key, value = match.groups()
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1].replace("''", "'")
            elif value in {"|", "|-", "|+", ">", ">-", ">+"}:
                raise ValueError("unsupported multiline agent metadata: " + path)
            add("$.interface." + key, value,
                "embedded_prompt" if key == "default_prompt" else "skill_catalog_metadata")
    elif path.startswith(".claude/hooks/"):
        # These known emitters contain instruction text inside executable files.
        # Record values by hash/size only; do not treat the shell/JS code as prose.
        for match in re.finditer(r"(?m)^cat <<\s*['\"]?([A-Z_]+)['\"]?\s*\n(.*?)^\1\s*$", content, re.S):
            add(f"line:{content.count(chr(10), 0, match.start(2)) + 1}:heredoc", match.group(2), "embedded_prompt")
        for match in re.finditer(r"const message = `(.*?)`\.trim\(\)", content, re.S):
            add(f"line:{content.count(chr(10), 0, match.start(1)) + 1}:message", match.group(1), "embedded_prompt")
    elif path.endswith((".toml", ".rules")):
        for number, line in enumerate(content.splitlines(), 1):
            if line.lstrip().startswith("#"):
                add(f"line:{number}", line, "configuration_comment")
        if path.endswith(".rules"):
            for node in ast.walk(ast.parse(content)):
                if isinstance(node, ast.Call):
                    for keyword in node.keywords:
                        if keyword.arg == "justification" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                            add(f"line:{keyword.value.lineno}:justification", keyword.value.value, "executable_policy_explanation")
    return fields


def validate_review_details(reviews: list[dict], definitions: dict) -> None:
    """Keep repeated deferred explanations in one auditable, referenced record."""
    for review in reviews:
        detail_id = review.get("detail_id")
        if detail_id is not None and detail_id not in definitions:
            raise ValueError("unknown review detail: " + str(detail_id))


def known_typescript_prompt_fields(path: str, content: str) -> list[dict]:
    """Hash declared literal surfaces; not a general JS parser or dynamic scan."""
    fields = []
    string = r'"(?:\\.|[^"\\])*"'

    def add(match, offset, kind):
        raw = match.group()
        value = json.loads(raw)
        if not re.search(r"[A-Za-z].*\s.*[A-Za-z]", value):
            return  # Type tags, delimiters and conditional session keys.
        start = offset + match.start()
        fields.append({"path": path, "line": content.count("\n", 0, start) + 1,
                       "source_start": start, "source_end": start + len(raw),
                       "kind": kind, "utf8_bytes": len(value.encode()),
                       "sha256": hashlib.sha256(value.encode()).hexdigest(),
                       "source_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                       "review_status": "metadata_only_not_semantically_reviewed"})

    for name, pattern in [
        ("dynamic_context_literal", r"function formatDynamicContext\b.*?(?=\n\})"),
        ("policy_literal", r"function staticPolicy\b.*?(?=\n\})"),
        ("summary_prompt_literal", r"systemPrompt:\s*\[.*?\]\.join\([^\n]+"),
    ]:
        block = re.search(pattern, content, re.S)
        if block is None:
            raise ValueError("declared prompt surface missing: " + path + ":" + name)
        for match in re.finditer(string, block.group()):
            add(match, block.start(), name)
    for match in re.finditer(r"\b(?:description|label):\s*(" + string + r")", content):
        literal = re.search(string, match.group())
        add(literal, match.start(), "tool_or_plugin_metadata")
    return fields


def additional_surfaces(ref: str) -> tuple[list[dict], list[dict]]:
    """Keep later discoveries separate from the experiment's frozen universe."""
    result = subprocess.check_output(
        ["git", "ls-tree", "-rzl", ref, "--", *ADDITIONAL_SURFACES], cwd=ROOT
    )
    records, fields = [], []
    for raw in result.split(b"\0"):
        if not raw:
            continue
        metadata, path_raw = raw.split(b"\t", 1)
        mode, object_type, oid, size = metadata.decode().split()
        path = path_raw.decode()
        if object_type != "blob":
            continue
        kind = ADDITIONAL_SURFACES[path]
        records.append({"path": path, "bytes": int(size), "git_blob": oid,
                        "mode": mode, "kind": kind,
                        "coverage": "metadata_only_outside_original_inventory_universe"})
        if kind in {"known_prompt_source", "generated_prompt_duplicate"}:
            content = subprocess.check_output(["git", "show", ref + ":" + path], cwd=ROOT).decode()
            fields.extend(known_typescript_prompt_fields(path, content))
    return sorted(records, key=lambda item: item["path"]), fields


def collect(ref: str, reviews: list[dict], file_coverage: dict | None = None) -> tuple[list[dict], list[dict], dict]:
    records = tree(ref)
    blobs = read_blobs(records)
    candidates = []
    fields = []
    reviewed = []
    for review in reviews:
        raw = blobs.get(review["path"])
        if raw is None:
            raise ValueError("review references an unread or excluded file: " + review["path"])
        content = raw.decode("utf-8")
        if "source_range" in review:
            position, stop = review["source_range"]
            if not (0 <= position < stop <= len(content)):
                raise ValueError("invalid source range: " + review["id"])
            needle = content[position:stop]
            if hashlib.sha256(needle.encode()).hexdigest() != review["source_sha256"]:
                raise ValueError("source range hash mismatch: " + review["id"])
        else:
            needle = review["source_excerpt"]
            count = content.count(needle)
            if count != 1:
                raise ValueError(f"review excerpt must match once, got {count}: {review['id']}")
            position = content.index(needle)
        enriched = {k: v for k, v in review.items() if k != "source_excerpt"}
        enriched.update({"line_start": content.count("\n", 0, position) + 1,
                         "line_end": content.count("\n", 0, position + len(needle)) + 1,
                         "source_sha256": hashlib.sha256(needle.encode()).hexdigest()})
        if review["category"] not in CATEGORIES and not (
            review["category"] is None and review.get("review_status", "").startswith("deferred_")
        ):
            raise ValueError("unsupported category: " + repr(review["category"]))
        reviewed.append(enriched)
    by_path = collections.defaultdict(list)
    for review in reviewed:
        by_path[review["path"]].append(review)
    for record in records:
        raw = blobs.get(record["path"])
        record["review_records"] = len(by_path[record["path"]])
        record["reviewed_claims"] = sum(r["category"] in CATEGORIES for r in by_path[record["path"]])
        record["deferred_records"] = sum(r["category"] is None for r in by_path[record["path"]])
        record["claim_candidates"] = 0
        if record["sensitive_metadata_only"]:
            record["coverage"] = "metadata_only_sensitive"
        elif record["mode"] == "120000":
            record["coverage"] = "symlink_metadata_only"
        elif raw is None:
            record["coverage"] = "executable_or_asset_metadata_only"
        elif record["path"].endswith(".rules") or record["kind"] in {"agent_configuration", "agent_hook"}:
            record["coverage"] = "embedded_field_metadata_only" if record["kind"] in {"agent_configuration", "agent_hook"} else "executable_policy_not_prose"
            fields.extend(embedded_fields(record["path"], raw.decode("utf-8")))
        else:
            record["coverage"] = "partial_semantic_review" if record["review_records"] else "automatically_segmented_not_reviewed"
            coverage = (file_coverage or {}).get(record["path"])
            if coverage:
                if hashlib.sha256(raw).hexdigest() != coverage["source_sha256"]:
                    raise ValueError("file coverage hash mismatch: " + record["path"])
                if coverage["status"] != "full_prose_triage_not_complete_semantic_verification":
                    raise ValueError("unsupported file coverage status: " + coverage["status"])
                record["coverage"] = coverage["status"]
            for start, end, kind, text in segments(raw.decode("utf-8")):
                category, reason = candidate_classification(text) if kind == "claim_candidate" else (None, kind)
                candidates.append({"path": record["path"], "line_start": start, "line_end": end,
                                   "kind": kind, "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
                                   "candidate_category": category, "review_status": "unreviewed",
                                   "reason": reason})
                record["claim_candidates"] += kind == "claim_candidate"
    summary = {"source_ref": ref, "source_commit": subprocess.check_output(
        ["git", "rev-parse", ref], cwd=ROOT, text=True).strip(),
        "files": len(records), "bytes": sum(r["bytes"] for r in records),
        "by_kind": dict(collections.Counter(r["kind"] for r in records)),
        "text_files": sum(r["kind"] not in {"skill_resource", "rule_resource", "agent_configuration", "agent_hook"} for r in records),
        "text_bytes": sum(r["bytes"] for r in records if r["kind"] not in {"skill_resource", "rule_resource", "agent_configuration", "agent_hook"}),
        "embedded_fields": len(fields),
        "embedded_prompt_fields": sum(f["kind"] == "embedded_prompt" for f in fields),
        "embedded_prompt_utf8_bytes": sum(f["utf8_bytes"] for f in fields if f["kind"] == "embedded_prompt"),
        "claim_candidate_spans": sum(c["kind"] == "claim_candidate" for c in candidates),
        "review_records": len(reviewed),
        "review_detail_definitions": "claims-review-definitions.json",
        "reviewed_claims": sum(r["category"] in CATEGORIES for r in reviewed),
        "deferred_claims": sum(r["category"] is None for r in reviewed),
        "reviewed_files": sum(bool(items) for items in by_path.values()),
        "full_prose_triage_files": sum(r["coverage"] == "full_prose_triage_not_complete_semantic_verification" for r in records),
        "reviewed_categories": dict(collections.Counter(r["category"] for r in reviewed if r["category"] in CATEGORIES)),
        "sensitive_metadata_only_files": [r["path"] for r in records if r["sensitive_metadata_only"]],
        "limitations": ["Sentence candidates are not exhaustive atomic semantic claims.",
                        "The baseline universe covers declared text file types and known embedded surfaces, not all dynamically constructed agent-facing strings.",
                        "Lexical classifications are triage, never evidence for deleting text.",
                        "Reviewed records can cover only part of a compound sentence or paragraph.",
                        "Review records may overlap; counts are not unique atomic claims.",
                        "Full prose triage means every candidate span has a disposition; deferred spans are not verified.",
                        "External or historical assertions remain deferred rather than being mislabeled as judgment.",
                        "No docs were empirically validated by the inventory itself.",
                        "Executable skills/assets have metadata coverage, not a code audit."]}
    return records, candidates, {"summary": summary, "reviews": reviewed, "fields": fields}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--reviews", type=Path, default=ROOT / "audit/agent-context/claims-review-source.json")
    parser.add_argument("--file-coverage", type=Path, default=ROOT / "audit/agent-context/claims-file-coverage.json")
    parser.add_argument("--review-definitions", type=Path, default=ROOT / "audit/agent-context/claims-review-definitions.json")
    parser.add_argument("--output", type=Path, default=ROOT / "audit/agent-context")
    parser.add_argument("--include-candidates", action="store_true",
                        help="also emit compressed unreviewed sentence spans (triage only)")
    args = parser.parse_args()
    reviews = read_json(args.reviews) if exists(args.reviews) else []
    definitions = read_json(args.review_definitions) if exists(args.review_definitions) else {}
    validate_review_details(reviews, definitions)
    file_coverage = read_json(args.file_coverage) if exists(args.file_coverage) else {}
    records, candidates, result = collect(args.ref, reviews, file_coverage)
    additional_records, additional_fields = additional_surfaces(args.ref)
    result["summary"]["additional_surfaces"] = {
        "files": len(additional_records),
        "bytes": sum(item["bytes"] for item in additional_records),
        "literal_fields": len(additional_fields),
        "files_index": "additional-surfaces.csv",
        "fields_index": "additional-embedded-fields.csv",
        "scope": "Later discoveries are separate from the original experiment inventory universe; generated duplicates are counted separately, and dynamic prompt enumeration is incomplete.",
    }
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "inventory.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    (args.output / "inventory-summary.json").write_text(json.dumps(result["summary"], indent=2) + "\n")
    write_json(args.output / "claims-reviewed.json", result["reviews"])
    (args.output / "claims-review-definitions.json").write_text(json.dumps(definitions, indent=2) + "\n")
    with (args.output / "inventory-embedded-fields.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "field", "kind", "utf8_bytes", "sha256", "review_status"])
        writer.writeheader()
        writer.writerows(result["fields"])
    for filename, items, columns in [
        ("additional-surfaces.csv", additional_records,
         ["path", "bytes", "git_blob", "mode", "kind", "coverage"]),
        ("additional-embedded-fields.csv", additional_fields,
         ["path", "line", "source_start", "source_end", "kind", "utf8_bytes", "sha256", "source_sha256", "review_status"]),
    ]:
        with (args.output / filename).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            writer.writerows(items)
    if args.include_candidates:
        with (args.output / "claims-candidates.jsonl.gz").open("wb") as raw_handle, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_handle, mtime=0
        ) as handle:
            for record in candidates:
                handle.write((json.dumps(record, separators=(",", ":")) + "\n").encode())
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
