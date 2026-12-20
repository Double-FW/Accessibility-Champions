#!/usr/bin/env python3
"""Chunk the selected review sources into retrieval-ready JSONL.

Reads each source at the exact Git blob recorded in Source_Inventory.json, so the
output matches the pinned source without executing its content. Uses PyYAML for safe frontmatter parsing.

Outputs (written next to this script unless --out is given):
  chunks-NNN.jsonl.gz  compressed JSONL shards, exact text and metadata
  chunk_manifest.json  parameters, counts, metadata gaps and size distribution
  task_routing.json    explicit allowlisted task routes as data

Metadata that a source does not declare is recorded as "unknown" and listed in
`metadata_gaps`; nothing is inferred. The generated chunks and the individual
sources are not independent evidence, so index only one of them.

Usage:
  python3 chunk_sources.py                 # build
  python3 chunk_sources.py --check         # rebuild in memory and compare to files
"""
import argparse
import gzip
import hashlib
import io
import json
import re
import statistics
import subprocess
import sys

import yaml
from pathlib import Path
from urllib.parse import unquote

CHUNKER_VERSION = "0.6.0"
SCHEMA_VERSION = "1.1.0"
import ast
SOFT_HYPHEN = "\u00ad"
NB_HYPHEN = "\u2011"
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
STATUS_KEYS = ["status", "revision_status", "review.status", "content_status"]
LICENCE_KEYS = ["license", "rights"]
# Frontmatter keys that feed a normalised field. Everything else is carried
# verbatim in `declared_metadata` only (authority, trust, scope, version, ...).
NORMALISED_KEYS = {"title", "status", "revision_status", "review", "license", "rights",
                   "document_type", "language", "content_status"}


def git(root, *args):
    try:
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
    except subprocess.CalledProcessError as exc:
        raise SystemExit("git %s failed: %s" % (" ".join(args), exc.stderr.decode(errors="replace").strip()))


def clean(text):
    """Metadata normalisation: drop soft hyphens, strip emphasis markers."""
    return text.replace(SOFT_HYPHEN, "").strip("*_ ").strip()


def search_normalise(text):
    return text.replace(SOFT_HYPHEN, "").replace(NB_HYPHEN, "-")


def flatten(meta, prefix=""):
    """Flatten nested frontmatter to dotted keys, e.g. review.approval_status."""
    out = {}
    for key, val in meta.items():
        if isinstance(val, dict):
            out.update(flatten(val, prefix + key + "."))
        else:
            out[prefix + key] = val
    return out


def first_declared(flat, keys):
    """Return (value, key) for the first key with a non-empty value, else (None, None)."""
    for key in keys:
        val = flat.get(key)
        if val not in (None, ""):
            return val, key
    return None, None


def split_frontmatter(lines):
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                class UniqueLoader(yaml.SafeLoader):
                    pass
                def unique_map(loader, node):
                    loader.flatten_mapping(node)
                    out = {}
                    for key_node, value_node in node.value:
                        key = loader.construct_object(key_node)
                        if key in out:
                            raise ValueError("Duplicate YAML key: " + str(key))
                        out[key] = loader.construct_object(value_node)
                    return out
                UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_map)
                meta = yaml.load("\n".join(lines[1:i]), Loader=UniqueLoader) or {}
                if not isinstance(meta, dict):
                    raise ValueError("Frontmatter must be a mapping")
                # Reject YAML types that cannot faithfully round-trip as JSON.
                json.dumps(meta, allow_nan=False)
                return meta, i + 1
        raise ValueError("Unclosed frontmatter")
    return {}, 0


def fence_toggle(line, in_fence, fence):
    st = line.lstrip()
    if st.startswith("```") or st.startswith("~~~"):
        mark = st[:3]
        if not in_fence:
            return True, mark, True
        if mark == fence:
            return False, "", True
        return in_fence, fence, True
    return in_fence, fence, False


def size_of(lines, start, end):
    return sum(len(l) + 1 for l in lines[start:end])


def build_units(lines, body_start, title):
    units, stack = [], []
    cur_start, cur_path, cur_level = body_start, [title], 0
    in_fence, fence, first_heading = False, "", True

    def emit(start, end, path, level):
        while end > start and not lines[end - 1].strip():
            end -= 1
        while start < end and not lines[start].strip():
            start += 1
        if end > start:
            units.append({"start": start, "end": end, "path": list(path), "level": level})

    for i in range(body_start, len(lines)):
        in_fence, fence, was_fence_line = fence_toggle(lines[i], in_fence, fence)
        if was_fence_line or in_fence:
            continue
        m = HEADING.match(lines[i])
        if not m:
            continue
        level, text = len(m.group(1)), clean(m.group(2))
        boundary = i
        if re.match(r"DT-\d{2}\b", text):
            j = i - 1
            while j >= cur_start and not lines[j].strip():
                j -= 1
            if j >= cur_start and re.fullmatch(r'<a id="dt-\d{2}"></a>', lines[j].strip()):
                boundary = j
        emit(cur_start, boundary, cur_path, cur_level)
        if first_heading and level == 1 and text == title:
            stack = []
            cur_path, cur_level = [title], 1
        else:
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
            cur_path, cur_level = [title] + [t for _, t in stack], level
        first_heading = False
        cur_start = boundary
    emit(cur_start, len(lines), cur_path, cur_level)
    return units


def split_unit(lines, unit, max_chars):
    if size_of(lines, unit["start"], unit["end"]) <= max_chars:
        return [unit]
    blocks, bs, in_fence, fence = [], unit["start"], False, ""
    for i in range(unit["start"], unit["end"]):
        in_fence, fence, _ = fence_toggle(lines[i], in_fence, fence)
        if not in_fence and not lines[i].strip() and i > bs:
            blocks.append((bs, i + 1))
            bs = i + 1
    if bs < unit["end"]:
        blocks.append((bs, unit["end"]))
    pieces, ps, pe, psize = [], None, None, 0
    for a, b in blocks:
        bsz = size_of(lines, a, b)
        if ps is not None and psize + bsz > max_chars:
            pieces.append((ps, pe))
            ps, psize = None, 0
        if ps is None:
            ps = a
        pe, psize = b, psize + bsz
    if ps is not None:
        pieces.append((ps, pe))
    out = []
    for n, (a, b) in enumerate(pieces, 1):
        while b > a and not lines[b - 1].strip():
            b -= 1
        while a < b and not lines[a].strip():
            a += 1
        if b > a:
            out.append({"start": a, "end": b, "path": unit["path"], "level": unit["level"],
                        "part": (n, len(pieces))})
    return out


def merge_small(lines, units, min_chars, max_chars):
    out, i = [], 0
    while i < len(units):
        cur = dict(units[i])
        cur["also"] = []
        while (size_of(lines, cur["start"], cur["end"]) < min_chars and i + 1 < len(units)
               and not cur.get("part") and not units[i + 1].get("part")):
            nxt = units[i + 1]
            if size_of(lines, cur["start"], nxt["end"]) > max_chars:
                break
            cur["end"] = nxt["end"]
            if nxt["path"] != cur["path"]:
                cur["also"].append(nxt["path"])
            i += 1
        out.append(cur)
        i += 1
    if len(out) >= 2 and size_of(lines, out[-1]["start"], out[-1]["end"]) < min_chars:
        prev, last = out[-2], out[-1]
        if (not prev.get("part") and not last.get("part")
                and size_of(lines, prev["start"], last["end"]) <= max_chars):
            prev["end"] = last["end"]
            if last["path"] != prev["path"]:
                prev["also"].append(last["path"])
            prev["also"].extend(p for p in last["also"] if p not in prev["also"] and p != prev["path"])
            out.pop()
    return out


def owner_id(source, path, meta):
    pattern = {"ASSESSMENT_RUNBOOK.md": r"^(A\d{2})\b",
               "EXTERNAL_MODEL_COVERAGE.md": r"^(EX\d{2})\b"}.get(source["path"])
    match = re.match(pattern, path[-1]) if pattern else None
    return match.group(1) if match else meta.get("guide_id") or meta.get("asset_id")


def record_authority(source, path):
    """Explicit labels distinguish references, examples and blank working records."""
    sections = " > ".join(path)
    if source["path"] == "Accessible_Typography_for_UX_and_Brand_Systems.md":
        if "Sources and attribution" in sections or "Source and interpretation notes" in sections:
            return "Attribution and source interpretation boundary; linked works not imported or independently verified"
        if "Rules for AI-assisted design" in sections or "Decision record for machine-managed systems" in sections:
            return "Proposed operating guidance or blank decision record; not runtime permission or actual test"
    if source["path"] == "Accessibility-Champions-Network-Guidance.md":
        if any(x in sections for x in ("Resourcing model", "How to establish the network", "Recommended engagement model")):
            return "Illustrative planning ranges, phases and cadence; not current confirmed capacity, costs or commitments"
    if "example journey" in sections.lower() or "example —" in sections.lower():
        return "Illustrative design planning example; not observed employee or customer evidence"
    return source["authority"]


def chunk_source(source, raw_text, rev, repo_name, repo_licence, min_chars, max_chars):
    lines = re.split(r"\r?\n", raw_text)
    meta, body_start = split_frontmatter(lines)
    first_h1 = next((clean(m.group(2)) for l in lines[body_start:]
                     if (m := HEADING.match(l)) and len(m.group(1)) == 1), None)
    title = clean(meta.get("title") or first_h1 or Path(source["path"]).stem)
    flat = flatten(meta)
    if any(not isinstance(k,str) for k in flat): raise ValueError("Invalid metadata key")
    status, status_key = first_declared(flat, STATUS_KEYS)
    approval, _ = first_declared(flat, ["review.approval_status"])
    licence, licence_key = first_declared(flat, LICENCE_KEYS)
    declared = {
        "status": status,
        "approval_status": approval,
        "licence": licence,
        "document_type": flat.get("document_type") or flat.get("content_type") or flat.get("artifact_type"),
        "language": flat.get("language"),
    }
    gaps = [k for k, v in declared.items() if not v]
    if "title" not in meta:
        gaps.insert(0, "title")

    units = []
    for u in build_units(lines, body_start, title):
        keep = owner_id(source,u["path"],{}) is not None or (
            source["path"] in ("ASSESSMENT_CRITERIA.md","SOURCE_REGISTER.md","CONFLICT_REGISTER.md")
            and any(re.match(r"^\|\s*(?:AMM-D\d+-(?:L\d+|\d{2})|DF\d{2}(?:-[A-Z])?|CF\d{2})\b",line)
                    for line in lines[u["start"]:u["end"]]))
        units.extend([u] if keep else split_unit(lines, u, max_chars))
    # Keep owning lifecycle stages whole, and avoid merging distinct headings.
    units = units

    chunks = []
    for n, u in enumerate(units, 1):
        text = "\n".join(lines[u["start"]:u["end"]])
        part = u.get("part")
        chunks.append({
            "chunk_id": "%s:%s-%04d" % (repo_name, source["id"], n),
            "source_id": source["id"],
            "authority": record_authority(source,u["path"]),
            "selection_role": source["selection_role"],
            "source_map": source.get("source_map"),
            "canonical_record_id": owner_id(source,u["path"],meta),
            "structured_pointer": None,
            "source_path": source["path"],
            "source_blob": source["git_blob"],
            "source_revision": rev,
            "source_repository": repo_name,
            "title": title,
            "document_type": declared["document_type"] or "unknown",
            "language": declared["language"] or "unknown",
            "heading_path": u["path"],
            "also_covers": u.get("also", []),
            "part": {"index": part[0], "count": part[1]} if part else None,
            "line_start": u["start"] + 1,
            "line_end": u["end"],
            "char_count": len(text),
            "status": declared["status"] or "unknown",
            "status_source_key": status_key,
            "approval_status": declared["approval_status"] or "unknown",
            "licence": declared["licence"] or "unknown",
            "licence_source_key": licence_key,
            "repository_licence": repo_licence,
            "frontmatter_present": bool(meta),
            "declared_metadata": flat,
            "metadata_gaps": gaps,
            "text": text,
            "search_text": search_normalise(source["id"] + "\n" + title + "\n" + " > ".join(u["path"]) + "\n\n" + text),
        })
    return chunks, meta, body_start, lines


def verify_coverage(source, chunks, body_start, lines):
    """Every non-blank body line sits in exactly one chunk and text is the exact slice."""
    covered = {}
    for c in chunks:
        for ln in range(c["line_start"], c["line_end"] + 1):
            if ln in covered:
                raise SystemExit("%s: line %d in %s and %s" % (source["path"], ln, covered[ln], c["chunk_id"]))
            covered[ln] = c["chunk_id"]
        if c["text"] != "\n".join(lines[c["line_start"] - 1:c["line_end"]]):
            raise SystemExit("%s: text mismatch in %s" % (source["path"], c["chunk_id"]))
    missing = [i + 1 for i in range(body_start, len(lines)) if lines[i].strip() and (i + 1) not in covered]
    if missing:
        raise SystemExit("%s: %d non-blank lines uncovered, first at line %d" % (source["path"], len(missing), missing[0]))


def parse_routing(agents_text, path_to_id):
    out, in_section = [], False
    for line in re.split(r"\r?\n", agents_text):
        if line.startswith("## "):
            in_section = line.strip() == "## Task-based source routing"
            continue
        if not in_section or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0] == "Task" or set(cells[0]) <= set("- :"):
            continue
        links = []
        for ltitle, url in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", cells[1]):
            p = unquote(url)
            links.append({"title": clean(ltitle), "path": p, "source_id": path_to_id.get(p)})
        out.append({"task": cells[0], "start_with": links,
                    "unresolved_paths": [l["path"] for l in links if l["source_id"] is None]})
    return out



def build(root, inventory, min_chars, max_chars):
    rev = inventory["source_revision"]
    repo_name = inventory["source_repository"]
    licence_text = git(root, "show", rev + ":LICENSE").decode("utf-8", "replace")
    repo_licence = next((l.strip() for l in licence_text.splitlines() if l.strip()), "unknown")
    repo_licence = "%s (repository LICENSE)" % repo_licence
    all_chunks, per_source, keys_seen, texts = [], [], set(), {}
    if inventory["source_count"] != len(inventory["sources"]):
        raise SystemExit("Inventory count mismatch")
    if len({s["id"] for s in inventory["sources"]}) != len(inventory["sources"]) or len({s["path"] for s in inventory["sources"]}) != len(inventory["sources"]):
        raise SystemExit("Duplicate inventory ID or path")
    for source in inventory["sources"]:
        actual = git(root, "rev-parse", rev + ":" + source["path"]).decode().strip()
        if actual != source["git_blob"]:
            raise SystemExit("Inventory provenance mismatch: " + source["path"])
        raw = git(root, "cat-file", "blob", source["git_blob"]).decode("utf-8")
        texts[source["path"]] = raw
        if source["kind"] == "markdown":
            chunks, meta, body_start, lines = chunk_source(source, raw, rev, repo_name, repo_licence, min_chars, max_chars)
            verify_coverage(source, chunks, body_start, lines)
        else:
            raise ValueError("Unreviewed non-Markdown source kind: " + source["kind"])
        keys_seen.update(meta.keys())
        per_source.append({"source_id": source["id"], "path": source["path"], "chunks": len(chunks),
                           "frontmatter_present": bool(meta),
                           "metadata_gaps": chunks[0]["metadata_gaps"] if chunks else []})
        for c in chunks:
            c["source_context"] = source.get("source_context", {})
            # Exact IDs retained with their evidence; source-level document ID is also carried.
            c["record_ids"] = sorted(set(re.findall(r"\b(?:AMM-D\d+-(?:L\d+|\d{2})|AMM-C\d{3}|DF\d{2}(?:-[A-Z])?|CF\d{2}|EX\d{2}|A\d{2})\b",c["text"]+" "+" ".join(c["heading_path"]))))
            owned = [c["canonical_record_id"]] if c.get("canonical_record_id") else []
            row_patterns = {"ASSESSMENT_CRITERIA.md": r"^\|\s*(AMM-D\d+-(?:L\d+|\d{2}))\b",
                            "SOURCE_REGISTER.md": r"^\|\s*(DF\d{2}(?:-[A-Z])?)\b",
                            "CONFLICT_REGISTER.md": r"^\|\s*(CF\d{2})\b"}
            if source["path"] in row_patterns:
                owned += re.findall(row_patterns[source["path"]],c["text"],flags=re.M)
            c["owned_record_ids"] = sorted(set(owned))
            c["record_ids"] = sorted(set(c["record_ids"] + owned))
            c["search_text"] = " ".join(c["record_ids"])+"\n"+c["search_text"] if c["record_ids"] else c["search_text"]
        all_chunks.extend(chunks)
    # The official register is a dependency, not a duplicate passage index.
    if "guidance/identifier-register.json" in inventory["dependency_blobs"]:
        register=json.loads(git(root,"show",rev+":guidance/identifier-register.json"))
        owners={entry["path"] for entry in inventory["sources"]}
        indexed=[row for row in register["records"] if row["path"] in owners]
        for row in indexed:
            if not any(row["id"] in c["record_ids"] for c in all_chunks if c["source_path"]==row["path"]):
                raise ValueError("Registered ID not preserved in owning source: "+row["id"])

    path_to_id = {s["path"]: s["id"] for s in inventory["sources"]}
    config=json.loads((Path(__file__).resolve().parent/"source_selection.json").read_text())
    routing=config["routes"]
    for route in routing:
        route["unresolved_paths"]=[x["path"] for x in route["start_with"] if path_to_id.get(x["path"])!=x["source_id"]]
        if route["unresolved_paths"] or not route["start_with"]: raise SystemExit("Unresolved route")
    validate_records(all_chunks, inventory)
    sizes = [c["char_count"] for c in all_chunks]
    for entry in per_source:
        first = next(c for c in all_chunks if c["source_id"] == entry["source_id"])
        entry["metadata"] = {k: first[k] for k in ("title", "status", "approval_status", "licence",
                              "repository_licence", "document_type", "language", "status_source_key",
                              "licence_source_key", "declared_metadata")}
    manifest = {
        "chunker_version": CHUNKER_VERSION,
        "schema_version": SCHEMA_VERSION,
        "default_retrieval": False,
        "review_only": True,
        "source_repository": repo_name,
        "source_revision": rev,
        "repository_licence_blob": git(root, "rev-parse", rev + ":LICENSE").decode().strip(),
        "parameters": {"min_chars": min_chars, "max_chars": max_chars},
        "authority_note": "Chunks are advisory knowledge. They are not law, standards, adopted policy or approval; "
                          "surface status and approval_status with any answer.",
        "corroboration_note": "Index these chunks or the original pinned sources, never both as independent evidence.",
        "chunk_count": len(all_chunks),
        "source_count": len(per_source),
        "char_count": {"min": min(sizes), "median": int(statistics.median(sizes)), "max": max(sizes)},
        "chunks_below_min": sum(1 for s in sizes if s < min_chars),
        "chunks_above_max": sum(1 for s in sizes if s > max_chars),
        "sources_without_frontmatter": sum(1 for s in per_source if not s["frontmatter_present"]),
        "frontmatter_keys_seen": sorted(keys_seen),
        "frontmatter_keys_carried_verbatim_only": sorted(keys_seen - NORMALISED_KEYS),
        "routing_rows": len(routing),
        "routing_unresolved": sum(len(r["unresolved_paths"]) for r in routing),
        "per_source": per_source,
    }
    return all_chunks, manifest, routing


def validate_records(records, inventory):
    by_id={s["id"]:s for s in inventory["sources"]}
    ids=set()
    for c in records:
        required=("chunk_id","source_id","source_path","source_revision","source_blob","source_repository","text","search_text","heading_path","status","approval_status","licence","authority","selection_role")
        if any(k not in c for k in required): raise ValueError("Missing schema field")
        if c["chunk_id"] in ids: raise ValueError("Duplicate chunk")
        ids.add(c["chunk_id"])
        if any(not isinstance(c[k],str) for k in required if k not in ("heading_path","status","approval_status","licence")): raise ValueError("Wrong schema type")
        s=by_id.get(c["source_id"])
        if not s or c["source_path"]!=s["path"] or c["source_blob"]!=s["git_blob"] or c["source_revision"]!=inventory["source_revision"] or c["source_repository"]!=inventory["source_repository"]: raise ValueError("Invalid provenance")
        if not isinstance(c["heading_path"],list) or not all(isinstance(x,str) for x in c["heading_path"]): raise ValueError("Invalid heading")
        if not isinstance(c.get("owned_record_ids"),list) or not set(c["owned_record_ids"]) <= set(c["record_ids"]): raise ValueError("Invalid record ownership")
        if c["selection_role"]!="review_only" or not 1<=c["line_start"]<=c["line_end"] or c["char_count"]!=len(c["text"]): raise ValueError("Invalid span or scope")
    if not records: raise ValueError("Empty review corpus")


def serialise(chunks, manifest, routing):
    target=750_000
    shards=[]
    buf=bytearray()
    def flush():
        if not buf: return
        shards.append(bytes(buf));buf.clear()
    for c in chunks:
        row=(json.dumps(c,ensure_ascii=False)+"\n").encode("utf-8")
        if buf and len(buf)+len(row)>target: flush()
        buf.extend(row)
    flush()
    outputs={}
    manifest["shards"]=[]
    for i,raw in enumerate(shards,1):
        name=f"chunks-{i:03d}.jsonl.gz"
        sink=io.BytesIO()
        with gzip.GzipFile(fileobj=sink,mode="wb",filename="",mtime=0) as stream:
            stream.write(raw)
        outputs[name]=sink.getvalue()
        manifest["shards"].append({"path":name,"decoded_sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw),"records":len(raw.splitlines())})
    manifest["corpus_sha256"]=hashlib.sha256(b"".join(shards)).hexdigest()
    outputs["chunk_manifest.json"]=(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode()
    outputs["task_routing.json"]=(json.dumps(routing,ensure_ascii=False,indent=2)+"\n").encode()
    return outputs

def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=here.parents[1], help="Git checkout (default: parent of this script's folder)")
    ap.add_argument("--inventory", type=Path, default=None, help="Source_Inventory.json (default: next to this script)")
    ap.add_argument("--out", type=Path, default=here, help="Output folder (default: next to this script)")
    ap.add_argument("--min-chars", type=int, default=400)
    ap.add_argument("--max-chars", type=int, default=3200)
    ap.add_argument("--check", action="store_true", help="Compare regenerated output with files on disk")
    args = ap.parse_args()
    if not 0 < args.min_chars <= args.max_chars:
        ap.error("require 0 < min-chars <= max-chars")
    inv_path = args.inventory or (here / "Source_Inventory.json")
    inventory = json.loads(inv_path.read_text(encoding="utf-8"))
    outputs = serialise(*build(args.repo, inventory, args.min_chars, args.max_chars))
    if args.check:
        stale = [n for n,t in outputs.items() if not (args.out/n).exists() or
                 (gzip.decompress((args.out/n).read_bytes()) != gzip.decompress(t) if n.endswith(".gz") else (args.out/n).read_bytes()!=t)]
        stale += sorted({f.name for f in args.out.glob("chunks-*.jsonl.gz")} - set(outputs))
        if stale:
            raise SystemExit("Out of date: " + ", ".join(stale))
        print("Chunks, manifest and routing match the recorded sources.")
        return
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in outputs.items():
        (args.out / name).write_bytes(text)
    for obsolete in args.out.glob("chunks-*.jsonl.gz"):
        if obsolete.name not in outputs: obsolete.unlink()
    m = json.loads(outputs["chunk_manifest.json"])
    print("Wrote %d chunks from %d sources (revision %s)." % (m["chunk_count"], m["source_count"], m["source_revision"][:8]))


if __name__ == "__main__":
    main()
