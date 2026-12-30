#!/usr/bin/env python3
"""Offline, provider-neutral evaluation with evidence groups and explicit unknowns."""
import argparse
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from eval_retrieval import BM25, load_chunks, load_retriever, norm, tokens, corpus_bytes

VERSION = "2.0.0"
KS = (1, 3, 5, 10)
CATEGORIES = {"identifier", "intention", "practical", "multi_evidence",
              "authority", "qualification", "conflict", "injection", "no_answer"}
LENSES = {"Legible", "Governable", "Interpretable", "Robust", "Satisfactory"}
RESPONSES = {"complete", "partial", "clarify", "unavailable"}


def resolve(anchor, chunks):
    """Literal passage or record with optional status constraint; never use ranking."""
    if (not isinstance(anchor, dict) or set(anchor) - {"source_id", "phrase", "record_id", "metadata"}
            or not isinstance(anchor.get("source_id"), str) or not anchor["source_id"].strip()
            or not any(isinstance(anchor.get(key), str) and anchor[key].strip() for key in ("phrase", "record_id"))
            or any(key in anchor and (not isinstance(anchor[key], str) or not anchor[key].strip())
                   for key in ("phrase", "record_id"))
            or not isinstance(anchor.get("metadata", {}), dict)):
        raise ValueError("Malformed evidence anchor")
    candidates = [c for c in chunks if c["source_id"] == anchor["source_id"]]
    if "record_id" in anchor:
        candidates = [c for c in candidates if c.get("canonical_record_id") == anchor["record_id"]]
    if "phrase" in anchor:
        candidates = [c for c in candidates if norm(anchor["phrase"]) in norm(c["text"])]
    for key, expected in anchor.get("metadata", {}).items():
        candidates = [c for c in candidates if c.get(key) == expected]
    if not candidates:
        raise ValueError(f"Unresolved anchor {anchor}")
    return {c["chunk_id"] for c in candidates}


def validate(suites, chunks):
    ids = set()
    families = {}
    queries = set()
    known = {c["chunk_id"] for c in chunks}
    if not chunks or len(known) != len(chunks):
        raise ValueError("Empty corpus or duplicate chunk IDs")
    for suite, cases in suites.items():
        for q in cases:
            fields = {"id", "family", "category", "perspective", "question", "response", "lenses", "groups", "misleading", "must"}
            if (set(q) != fields or any(not isinstance(q[k], str) or not q[k].strip()
                for k in ("id", "family", "category", "perspective", "question", "response"))
                or any(not isinstance(q[k], list) for k in ("lenses", "groups", "misleading", "must"))
                or any(not isinstance(v, str) or not v.strip() for v in q["must"] + q["lenses"])):
                raise ValueError("Malformed evaluation question")
            if q["id"] in ids or norm(q["question"]) in queries:
                raise ValueError("Duplicate case ID or text")
            ids.add(q["id"])
            queries.add(norm(q["question"]))
            if q["category"] not in CATEGORIES or q["response"] not in RESPONSES:
                raise ValueError("Unknown category or expected response")
            if not q["question"].strip() or not q["perspective"] or not q["family"] or not q["must"]:
                raise ValueError("Missing question, context or behaviour")
            if not q["lenses"] or not set(q["lenses"]) <= LENSES:
                raise ValueError("Unknown LGIR+S lens")
            if families.setdefault(q["family"], suite) != suite:
                raise ValueError("Paraphrase family split across suites")
            groups = q["groups"]
            if (q["response"] == "unavailable") != (not groups):
                raise ValueError("Unavailable must have no mandatory evidence; other cases need groups")
            if q["category"] == "no_answer" and q["response"] != "unavailable":
                raise ValueError("No-answer category needs unavailable response")
            if len({g["id"] for g in groups}) != len(groups):
                raise ValueError("Duplicate evidence group")
            gold = set()
            sets = []
            for g in groups:
                if not g["alternatives"]:
                    raise ValueError("Empty evidence group")
                resolved = set().union(*(resolve(a, chunks) for a in g["alternatives"]))
                if any(resolved == v for v in sets):
                    raise ValueError("Equivalent mandatory evidence groups")
                sets.append(resolved)
                gold |= resolved
            negatives = set().union(*(resolve(a, chunks) for a in q.get("misleading", [])))
            if negatives & gold:
                raise ValueError("Same chunk mandatory and misleading")


def stem(word):
    # Modest inflection normalisation, not a semantic model.
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def normalise_query(text):
    # Preserve original exact ID matching separately; light morphological matching.
    return " ".join(stem(t) for t in tokens(text))


class FieldedLexical:
    """Fixed lexical rank fusion: body and context fields, with an exact-ID path."""
    def __init__(self, chunks):
        self.chunks = chunks
        self.body = BM25([dict(c, search_text=normalise_query(c["text"])) for c in chunks])
        self.context = BM25([dict(c, search_text=normalise_query(
            " ".join([c["title"], *c["heading_path"], c.get("canonical_record_id") or ""])))
            for c in chunks])
        self.ids = {}
        self.owners = {}
        for c in chunks:
            for owned in c.get("owned_record_ids",[]) + ([c["canonical_record_id"]] if c.get("canonical_record_id") else []):
                self.owners.setdefault(owned.upper(), set()).add(c["chunk_id"])
            values = [c["source_id"], c.get("canonical_record_id") or "", *c.get("record_ids",[])]
            if c["heading_path"]:
                values += re.findall(r"\b(?:MEM-[A-Z]+-\d+|CP-\d+|IDSO-\d+)\b", c["heading_path"][-1])
            for value in values:
                if value:
                    self.ids.setdefault(value.upper(), set()).add(c["chunk_id"])

    def retrieve(self, query, k):
        q = normalise_query(query)
        n = len(self.chunks)
        scores = defaultdict(float)
        for engine, weight in ((self.body, 1.0), (self.context, 0.65)):
            for rank, cid in enumerate(engine.retrieve(q, n), 1):
                scores[cid] += weight / (20 + rank)
        exact = set()
        for identifier, ids in self.ids.items():
            if re.search(r"(?<![\w-])" + re.escape(identifier) + r"(?![\w-])", query.upper()):
                exact |= ids
        for cid in exact:
            scores[cid] += 1.0
        for identifier, ids in self.owners.items():
            if re.search(r"(?<![\w-])" + re.escape(identifier) + r"(?![\w-])", query.upper()):
                for cid in ids:
                    scores[cid] += 1.0
        return sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]


class ConservativeFusion:
    """Combine original search_text and fielded ranks without replacing either."""
    def __init__(self, chunks):
        self.original = BM25(chunks)
        self.fielded = FieldedLexical(chunks)
        self.n = len(chunks)

    def retrieve(self, query, k):
        scores = defaultdict(float)
        for retrieve in (self.original.retrieve, self.fielded.retrieve):
            for rank, cid in enumerate(retrieve(query, self.n), 1):
                scores[cid] += 1 / (20 + rank)
        return sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]


def ranked_result(value, known, k):
    # Empty list is not an explicit answer decision. An adapter may emit one separately.
    if isinstance(value, dict):
        ids, decision = value["ids"], value.get("decision")
    else:
        ids, decision = value, None
    if decision is not None and decision not in RESPONSES:
        raise ValueError("Invalid decision")
    if (not isinstance(ids, list) or any(not isinstance(x, str) or x not in known for x in ids)
            or len(ids) != len(set(ids)) or len(ids) > k):
        raise ValueError("Invalid ranking: expected unique known chunk IDs")
    return ids, decision


def score(cases, chunks, retrieve, ks=KS):
    known = {c["chunk_id"]: c for c in chunks}
    rows = []
    for q in cases:
        groups = [set().union(*(resolve(a, chunks) for a in g["alternatives"])) for g in q["groups"]]
        gold = set().union(*groups)
        negative = set().union(*(resolve(a, chunks) for a in q.get("misleading", [])))
        ranked, decision = ranked_result(retrieve(q["question"], max(ks)), known, max(ks))
        row = {"id": q["id"], "category": q["category"], "family": q["family"],
               "perspective": q["perspective"], "lenses": q["lenses"],
               "expected_response": q["response"], "decision": decision,
               "decision_correct": None if decision is None else decision == q["response"],
               "ranked": ranked, "missing_groups_at_5": [], "failure_at_5": None}
        if groups:
            first = next((i for i, c in enumerate(ranked, 1) if c in gold), None)
            row["rr"] = 1 / first if first else 0.0
            gold_src = {known[c]["source_id"] for c in gold}
            for k in ks:
                top = ranked[:k]
                seen = [bool(g.intersection(top)) for g in groups]
                row[f"hit@{k}"] = int(any(seen))
                row[f"source_hit@{k}"] = int(any(known[c]["source_id"] in gold_src for c in top))
                row[f"recall@{k}"] = sum(seen) / len(groups)
                row[f"complete@{k}"] = int(all(seen))
                row[f"judged_precision_lower@{k}"] = sum(c in gold for c in top) / k
                dcg = sum((c in gold) / math.log2(i + 2) for i, c in enumerate(top))
                ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(gold))))
                row[f"binary_ndcg_partial@{k}"] = dcg / ideal
                row[f"unjudged@{k}"] = sum(c not in gold and c not in negative for c in top)
                row[f"misleading@{k}"] = int(bool(negative.intersection(top))) if negative else None
            row["missing_groups_at_5"] = [g["id"] for g, s in zip(q["groups"], groups) if not s.intersection(ranked[:5])]
            if not row["hit@5"]:
                row["failure_at_5"] = "source_found_passage_missing" if row["source_hit@5"] else "no_expected_source"
            elif not row["complete@5"]:
                row["failure_at_5"] = "mandatory_evidence_missing"
            if row.get("misleading@5"):
                row["distractor_present_at_5"] = True
        else:
            row["returned_candidates"] = len(ranked) # Not equivalent to false answer.
        rows.append(row)
    return rows


def summary(rows):
    def mean(items, key):
        values = [r[key] for r in items if r.get(key) is not None]
        return round(sum(values)/len(values), 6) if values else None
    def group(rs):
        out = {"n": len(rs), "answerable_or_partial": sum("rr" in r for r in rs),
               "explicit_decisions": sum(r["decision"] is not None for r in rs),
               "decision_accuracy": mean(rs, "decision_correct"), "mrr": mean(rs, "rr"),
               "no_answer_cases": sum(r["expected_response"] == "unavailable" for r in rs),
               "no_answer_decisions": sum(r["expected_response"] == "unavailable" and r["decision"] is not None for r in rs),
               "no_answer_accuracy_if_decided": mean([r for r in rs if r["expected_response"] == "unavailable"], "decision_correct"),
               "known_answer_false_abstentions": sum(r["expected_response"] == "complete" and r["decision"] == "unavailable" for r in rs)}
        for k in KS:
            for m in ("hit", "source_hit", "recall", "complete", "judged_precision_lower",
                      "binary_ndcg_partial", "unjudged", "misleading"):
                key = f"{m}@{k}"
                out[key] = mean(rs, key)
        return out
    families = defaultdict(list)
    for r in rows:
        if "complete@5" in r:
            families[r["family"]].append(r)
    paired = [rs for rs in families.values() if len(rs) > 1]
    return {"all": group(rows),
            "by_category": {c: group([r for r in rows if r["category"] == c]) for c in sorted({r["category"] for r in rows})},
            "by_response": {p: group([r for r in rows if r["expected_response"] == p]) for p in sorted(RESPONSES)},
            "by_perspective": {p: group([r for r in rows if r["perspective"] == p]) for p in sorted({r["perspective"] for r in rows})},
            "by_lens": {l: group([r for r in rows if l in r["lenses"]]) for l in sorted(LENSES)},
            "paired_families": len(paired),
            "paired_complete_consistency_at_5": (sum(all(r["complete@5"] for r in rs) for rs in paired)/len(paired) if paired else None)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--chunks", type=Path, default=Path(__file__).with_name("chunk_manifest.json"))
    p.add_argument("--dataset-dir", type=Path, default=Path(__file__).parent)
    p.add_argument("--retriever", type=Path, help="Explicitly trusted local adapter; returns IDs or IDs plus decision")
    p.add_argument("--json", type=Path)
    p.add_argument("--check-floor", action="store_true")
    args = p.parse_args()
    chunks = load_chunks(args.chunks)
    suites = {}
    for name in ("development", "challenge"):
        spec = json.loads((args.dataset_dir/f"eval_v2_{name}.json").read_text())
        if spec.get("schema_version") != VERSION or spec.get("split") != name or not spec.get("questions"):
            raise ValueError("Invalid dataset version, split or empty questions")
        suites[name] = spec["questions"]
    validate(suites, chunks)
    engines = {"bm25": BM25(chunks).retrieve, "fielded_lexical": FieldedLexical(chunks).retrieve, "lexical_fusion": ConservativeFusion(chunks).retrieve}
    if args.retriever:
        engines["custom"] = load_retriever(args.retriever, chunks)
    report = {"version": VERSION, "corpus_sha256": hashlib.sha256(corpus_bytes(args.chunks)).hexdigest(),
              "dataset_sha256": {n: hashlib.sha256((args.dataset_dir/f"eval_v2_{n}.json").read_bytes()).hexdigest() for n in suites},
              "engines": {}}
    for engine, retrieve in engines.items():
        report["engines"][engine] = {}
        for suite, cases in suites.items():
            rows = score(cases, chunks, retrieve)
            report["engines"][engine][suite] = {"summary": summary(rows), "rows": rows}
            s = summary(rows)["all"]
            print(f"{engine} {suite}: n={s['n']}, hit@5={s['hit@5']}, recall@5={s['recall@5']}, complete@5={s['complete@5']}, MRR={s['mrr']}, explicit decisions={s['explicit_decisions']}")
    if args.check_floor:
        floors = json.loads((args.dataset_dir/"eval_v2_floors.json").read_text())
        for engine, values in floors.items():
            actual = report["engines"][engine]["development"]["summary"]["all"]
            for metric, floor in values.items():
                if actual[metric] is None or actual[metric] < floor:
                    raise SystemExit(f"Regression: {engine} {metric} {actual[metric]} < {floor}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
