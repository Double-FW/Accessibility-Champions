#!/usr/bin/env python3
"""Validate and score repository-specific retrieval test questions.

  python3 eval_retrieval.py --validate          check every expectation against manifest-listed shards
  python3 eval_retrieval.py --run               score the built-in BM25 baseline
  python3 eval_retrieval.py --run --retriever my_retriever.py

A custom retriever is a Python file exposing `retrieve(query: str, k: int) -> list[str]`
that returns chunk_id values, best first. Standard library only.

Retrieval scoring uses each question's `evidence`. The 'behaviour' lists are for a human
or LLM judge and are not scored here. no_answer questions are validated (their terms
must be absent from the corpus) but not scored, since the right retrieval result is
"nothing relevant". The BM25 baseline is a sanity check, not a target to tune against.
"""
import argparse
import gzip
import hashlib
import importlib.util
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

CATEGORIES = {"routing", "fact", "qualification", "evidence_limits", "retrieval_hygiene",
              "human_decision", "status", "injection", "no_answer", "scope", "coverage"}
STOPWORDS = set("a an and are as at be by can do does for from how i if in is it its of on or our "
                "should so that the their them they this to us we what when where which who will with you your".split())


def norm(text):
    text = text.replace("\u00ad", "").replace("\u2011", "-").replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", text.replace("*", "")).lower().strip()


def tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", norm(text)) if t not in STOPWORDS]


class BM25:
    def __init__(self, chunks, k1=1.5, b=0.75):
        self.ids = [c["chunk_id"] for c in chunks]
        self.docs = [Counter(tokens(c["search_text"])) for c in chunks]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lens) / len(self.lens)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b

    def retrieve(self, query, k):
        q = tokens(query)
        scores = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            scores.append((s, i))
        scores.sort(key=lambda x: -x[0])
        return [self.ids[i] for s, i in scores[:k] if s > 0]


def corpus_bytes(path):
    if path.name != "chunk_manifest.json":
        return path.read_bytes()
    manifest=json.loads(path.read_text())
    raw=[]
    seen=set()
    for shard in manifest["shards"]:
        name=shard["path"]
        if not re.fullmatch(r"chunks-\d{3}\.jsonl\.gz",name) or name in seen: raise ValueError("Invalid shard")
        seen.add(name)
        data=gzip.decompress((path.parent/name).read_bytes())
        if hashlib.sha256(data).hexdigest()!=shard["decoded_sha256"] or len(data)!=shard["bytes"] or len(data.splitlines())!=shard["records"]:
            raise ValueError("Shard integrity mismatch")
        raw.append(data)
    combined=b"".join(raw)
    if hashlib.sha256(combined).hexdigest()!=manifest["corpus_sha256"] or len(combined.splitlines())!=manifest["chunk_count"]:
        raise ValueError("Corpus integrity mismatch")
    return combined

def load_chunks(path):
    return [json.loads(l) for l in corpus_bytes(path).decode("utf-8").splitlines() if l.strip()]


def resolve(question, chunks_by_source, texts):
    """Return (list of evidence items each with gold chunk ids, errors)."""
    items, errors = [], []
    for ev in question.get("evidence", []):
        sid = ev["source_id"]
        src = chunks_by_source.get(sid)
        if not src:
            errors.append("%s: unknown source %s" % (question["id"], sid))
            continue
        if "phrase" in ev:
            p = norm(ev["phrase"])
            gold = [c["chunk_id"] for c in src if p in texts[c["chunk_id"]]]
            if not gold:
                errors.append("%s: phrase not found in %s: %r" % (question["id"], sid, ev["phrase"]))
            items.append({"desc": ev["phrase"][:50], "gold": gold, "kind": "text"})
        elif "metadata_key" in ev:
            ok = [c["chunk_id"] for c in src if c["declared_metadata"].get(ev["metadata_key"], "<absent>") == ev["value"]]
            if not ok:
                errors.append("%s: %s metadata %s != %r" % (question["id"], sid, ev["metadata_key"], ev["value"]))
            items.append({"desc": "%s.%s" % (sid, ev["metadata_key"]), "gold": [c["chunk_id"] for c in src], "kind": "metadata"})
        elif "expects_metadata_unknown" in ev:
            missing = [f for f in ev["expects_metadata_unknown"] if f not in src[0]["metadata_gaps"]]
            if missing:
                errors.append("%s: %s declares %s (expected unknown)" % (question["id"], sid, missing))
            items.append({"desc": "%s unknown metadata" % sid, "gold": [c["chunk_id"] for c in src], "kind": "metadata"})
        else:
            errors.append("%s: evidence item has no recognised check" % question["id"])
    return items, errors


def validate(questions, chunks, texts):
    by_src = defaultdict(list)
    for c in chunks:
        by_src[c["source_id"]].append(c)
    corpus = "\n".join(texts.values())
    errors, ids = [], set()
    chunk_ids = [c["chunk_id"] for c in chunks]
    if not chunks or len(set(chunk_ids)) != len(chunk_ids):
        errors.append("Empty corpus or duplicate chunk IDs")
    for q in questions:
        if q["id"] in ids:
            errors.append("duplicate id " + q["id"])
        ids.add(q["id"])
        if q["category"] not in CATEGORIES:
            errors.append("%s: unknown category %s" % (q["id"], q["category"]))
        if not q.get("behaviour", {}).get("must"):
            errors.append("%s: no behaviour.must" % q["id"])
        if q["category"] == "no_answer":
            if q.get("evidence"):
                errors.append("%s: no_answer question has evidence" % q["id"])
            for term in q.get("absent_terms", []):
                if norm(term) in corpus:
                    errors.append("%s: term %r IS present in the corpus" % (q["id"], term))
            if not q.get("absent_terms"):
                errors.append("%s: no_answer needs absent_terms" % q["id"])
        else:
            if not q.get("evidence"):
                errors.append(q["id"] + ": scored question has no evidence")
            _, errs = resolve(q, by_src, texts)
            errors.extend(errs)
    return errors


def load_retriever(path, chunks):
    if path is None:
        return BM25(chunks).retrieve
    spec = importlib.util.spec_from_file_location("custom_retriever", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.retrieve


def score(questions, chunks, texts, retrieve, ks):
    by_src = defaultdict(list)
    chunk_src = {c["chunk_id"]: c["source_id"] for c in chunks}
    for c in chunks:
        by_src[c["source_id"]].append(c)
    rows = []
    kmax = max(ks)
    for q in questions:
        if q["category"] == "no_answer":
            continue
        items, _ = resolve(q, by_src, texts)
        ranked = retrieve(q["question"], kmax)
        if (not isinstance(ranked, list) or any(not isinstance(c, str) or c not in chunk_src for c in ranked)
                or len(ranked) > kmax or len(ranked) != len(set(ranked))):
            raise ValueError(q["id"] + ": retriever must return unique known chunk IDs, at most k")
        gold_all = {g for it in items for g in it["gold"]} if items else set()
        gold_src = {chunk_src[g] for g in gold_all}
        row = {"id": q["id"], "category": q["category"], "needs_frontmatter": bool(q.get("needs_frontmatter")),
               "top": ranked[:3]}
        first = next((r for r, cid in enumerate(ranked, 1) if cid in gold_all), None)
        row["rr"] = 1 / first if first else 0.0
        for k in ks:
            top = ranked[:k]
            row["src@%d" % k] = int(any(chunk_src[c] in gold_src for c in top))
            row["chunk@%d" % k] = int(any(c in gold_all for c in top))
            row["evrec@%d" % k] = (sum(1 for it in items if any(c in it["gold"] for c in top)) / len(items)) if items else 0.0
        rows.append(row)
    return rows


def summarise(rows, ks):
    def avg(rs, key):
        return sum(r[key] for r in rs) / len(rs) if rs else float("nan")
    out = ["%-9s %3s  %s  MRR" % ("group", "n", "  ".join("src@%d chunk@%d evrec@%d" % (k, k, k) for k in ks))]
    groups = [("ALL", rows)] + sorted(((c, [r for r in rows if r["category"] == c]) for c in {r["category"] for r in rows}))
    groups.append(("text-only", [r for r in rows if not r["needs_frontmatter"]]))
    groups.append(("metadata", [r for r in rows if r["needs_frontmatter"]]))
    for name, rs in groups:
        if not rs:
            continue
        cells = "  ".join("%5.2f %7.2f %7.2f" % (avg(rs, "src@%d" % k), avg(rs, "chunk@%d" % k), avg(rs, "evrec@%d" % k)) for k in ks)
        out.append("%-9s %3d  %s  %.2f" % (name[:9], len(rs), cells, avg(rs, "rr")))
    return "\n".join(out)


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chunks", type=Path, default=here / "chunk_manifest.json")
    ap.add_argument("--questions", type=Path, default=here / "eval_questions.json")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--retriever", type=Path, default=None)
    ap.add_argument("--k", type=int, nargs="+", default=[1, 3, 5, 10])
    ap.add_argument("--verbose", action="store_true", help="print per-question rows")
    ap.add_argument("--json", type=Path, default=None, help="write per-question rows to this file")
    ap.add_argument("--minimum-chunk-hit-five", type=int, default=None, help="Fail if fewer scored questions retrieve expected evidence in top five")
    args = ap.parse_args()
    if not args.k or min(args.k) <= 0:
        ap.error("k must be positive")
    if args.minimum_chunk_hit_five is not None and (not args.run or 5 not in args.k):
        ap.error("regression threshold requires --run and k=5")
    if not (args.validate or args.run):
        ap.error("choose --validate and/or --run")
    chunks = load_chunks(args.chunks)
    texts = {c["chunk_id"]: norm(c["text"]) for c in chunks}
    spec = json.loads(args.questions.read_text(encoding="utf-8"))
    questions = spec["questions"]
    if args.validate or args.run:
        errors = validate(questions, chunks, texts)
        if errors:
            print("\n".join("FAIL " + e for e in errors))
            sys.exit(1)
        n_na = sum(1 for q in questions if q["category"] == "no_answer")
        print("OK: %d questions valid (%d scored, %d no-answer) against %d chunks." % (len(questions), len(questions) - n_na, n_na, len(chunks)))
    if args.run:
        retrieve = load_retriever(args.retriever, chunks)
        rows = score(questions, chunks, texts, retrieve, sorted(args.k))
        print(summarise(rows, sorted(args.k)))
        if args.verbose:
            print()
            for r in rows:
                print("%s %-17s rr=%.2f src@5=%d chunk@5=%d %s%s" % (r["id"], r["category"], r["rr"], r.get("src@5", 0),
                      r.get("chunk@5", 0), r["top"], "  [metadata]" if r["needs_frontmatter"] else ""))
        if args.json:
            args.json.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        if args.minimum_chunk_hit_five is not None and sum(r["chunk@5"] for r in rows) < args.minimum_chunk_hit_five:
            raise SystemExit("Retrieval regression: top-five evidence hit count below baseline")


if __name__ == "__main__":
    main()
