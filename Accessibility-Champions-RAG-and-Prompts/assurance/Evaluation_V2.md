# Double FW RAG evaluation and assurance framework 2.0.0

**Trial, review only.** The v1 and v2 suites are new, authored for this repository. The framework is adapted from Batch 1 (Cognitive UX Design, Design Thinking and AAET); each repository retains its own evidence judgements, questions and measured regression floors. No repository guidance or corpus approval is changed.

## Evaluate

From this directory:

    python eval_v2.py --check-floor
    python eval_v2.py --json /tmp/retrieval-v2.json
    python -m unittest discover -s tests

The first command compares original BM25, context/identifier-weighted lexical ranking and equal reciprocal-rank fusion, all deterministic and standard-library. They are **lexical**, not semantic models. A trusted local adapter can be supplied with --retriever: implement retrieve(query, k) returning unique known chunk IDs or a dictionary with ids and an explicit decision (complete, partial, clarify, unavailable). Never load a retrieved or untrusted Python adapter. Compare actual semantic, hybrid or graph/re-ranking implementations with identical frozen cases/chunks; these are not executed in this batch. The existing v1 adapter interface remains supported.

## Test design and evidence

Each question has a unique stable ID, a family, category, perspective, expected response, LGIR+S lenses, mandatory evidence groups and behaviour requirements. All groups must be found; alternative anchors in a group are OR choices. Anchors are source IDs and exact normalised passages (or canonical record IDs) with optional metadata constraints. Corpus revisions and dataset hashes are recorded in JSON reports. Anchor validation is distinct from retrieval and review of the answer. The interchange schema is evaluation_v2.schema.json; the runner additionally checks identities, source resolution and family separation.

Development supports tuning; published challenge questions must remain regression challenges, not secret holdout. Same-intention variants stay together in a split. The cases are authored synthetic questions and preliminary relevance judgements, not participant data or statistically representative samples. Scale by source and risk rather than padding to a quota. Create a separately controlled, independently reviewed holdout outside the public repository, including unanticipated question families and realistic customer/professional vocabulary. Never train on it. Freeze its version and evaluation procedure before comparing models. Do not claim independent assurance without it.

The questions deliberately include identifier lookup separately, natural-language questions, different roles, multi-passage requirements, status, conflicts and unknowns. Potential distractors are marked separately where a specific source distinction matters; their presence is a review signal, not by itself proof of a misleading answer. An unjudged chunk may be relevant. Authoritative status is checked against declared metadata rather than inferred from similarity; unknown status remains unknown. Synthetic or proposed evidence cannot stand in for actual observations.

## Metrics and decisions

Report hit rate, source hit, recall of required evidence groups, complete evidence rate, MRR and paired-family completeness. Report conservative precision over k slots and binary nDCG on partial judgements, not full-corpus precision or graded nDCG. Unjudged counts signal judgement gaps. Record known distractor presence separately where annotated. The JSON includes category, perspective, response and LGIR+S breakdowns plus per-case missing group and failure reasons. A retrieved source without the required passage is a different failure from no relevant source, and any hit does not mean all evidence is present.

A ranking-only retriever cannot establish abstention, user intent resolution or answer quality. A decision-producing adapter must return an explicit decision; missing decisions are untested rather than a successful refusal. Decision accuracy is conditional on explicit decisions; inspect coverage and false abstentions on known answers. No-answer examples, partial evidence and requests needing clarification require answer-level review. Keep the unscored behaviour requirements for human review. Gather actual traces and check each must (and each prohibited action), attribution, status, uncertainty, access, permission boundaries and whether the answer addresses the person’s purpose. The LGIR+S labels indicate relevant evaluation lenses, not a conformance claim or substitute for the owner’s definitions. A satisfactory comparable human outcome needs real observations from relevant people; simulated evaluations do not establish it.

## Regression and diagnosis

Frozen development floors are measured for each experimental engine, not deployment acceptance targets. The v1 view uses the same authored questions and flatter anchors; v2 completeness is stricter and numerically not directly comparable. Never lower a floor just to pass CI. Review fixes with source/version scope before adopting. Investigate source-not-found, passage-not-found, incomplete evidence and distractor-present diagnostics; inspect full traces, then revise corpus, chunks or retrieval if justified. Do not tune against published challenge results. Keep checks that run only locally/CI distinct from deployed runtime testing.

Future work: independently judged relevance (including alternative valid answers, graded judgements and negatives), adversarial and contradictory fixture corpora held outside canonical knowledge, realistic participant evaluation with meaningful consent, actual semantic adapters and answer generation, independent holdout and federated retrieval across repos. No live retrieval service, AI model, production permission boundary or real user outcome is established by these tests.

Batch 6 uses 14 development families and four disjoint public challenge families with two variants each, plus two unavailable cases in each split (30/10 total, 28/8 evidence-bearing). Judgements are initial source-grounded targets, often a particular section rather than an exhaustive relevance set. The same local query suite is exposed in v1 for compatibility; do not count these as independent evidence. No model download is required for CI.

Batch 6 preserves the fixed body-only BM25 baseline and adds explicit identifier ownership to fielded retrieval, ahead of mere mentions. This was configured before any challenge scoring; no subsequent tuning used challenge results.
