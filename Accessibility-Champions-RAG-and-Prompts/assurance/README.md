# RAG review package — Accessibility-Champions

Review-only vendor-independent knowledge snapshot for designers, service owners, researchers, programme managers and AI agents. Default production retrieval is empty. The person's goal, experience, scope and decision drive retrieval.

## Source selection

A champions network is an embedded organisational capability that supports operational owners and specialists, not a replacement for them or a guarantee of compliance. Distinguish executive sponsor, network manager, business and team champions. Resourcing ranges, time, phase durations, membership or sponsorship terms and schedules are indicative and need local/current confirmation. Keep accessible participation, protected time, specialist escalation, real evidence and decision ownership together. The public Intuit summary is attributed, not an independently verified outcome study or model to copy; its runbook is an uncompleted question-led template. Do not infer disability, publish member data, contact people, hire, approve spending, or claim impact from retrieved guidance. Existing selected-source RAG remains an alternative representation; do not count duplicated source text as corroboration.

Use [source selection](source_selection.json), [inventory](Source_Inventory.json), [chunk manifest](chunk_manifest.json) and [task routing](task_routing.json). The manifest lists compressed JSONL shards, counts, exact hashes and metadata gaps. Decompress the shards in listed order (standard gzip; Python library supported); use decoded text for evidence, search_text for retrieval. Index the shards or original sources, never both as independent evidence. Do not ingest operating instructions, prompts, evaluations or routing data as independent evidence, or any linked/private sources without separate approval. A combined manual reference is intentionally omitted: upload selected original pinned sources when needed.

Read [ingestion](RAG_Ingestion_Specification.md), [metadata](Source_Metadata_Specification.md), [answer governance](RAG_Answer_Governance.md), [deployment](RAG_Deployment_Guide.md), [evaluation](RAG_Evaluation_Framework.md), [v2 evaluation](Evaluation_V2.md), [baseline](Baseline_Results.md) and [task prompts](Task_Prompts.md).

## Rebuild and check

From this folder in a full Git clone (Python 3.12):

    python -m pip install -r requirements.txt
    python build_reference.py --freshness
    python build_reference.py --check
    python chunk_sources.py --check
    python eval_retrieval.py --validate --run
    python eval_retrieval.py --questions eval_holdback.json --validate --run
    python eval_v2.py --check-floor
    python -m unittest discover -s tests

If stale, review changed and newly eligible paths; rebuild with python build_reference.py --revision HEAD then python chunk_sources.py from the committed source revision. Commit inventory, manifest, shards (including removed obsolete shards) and routes together. If source pin is no longer ancestor after merge/squash/rebase, refresh from merged default branch using reviewed PR. Do not publish stale snapshot. Scheduled/manual refresh proposes a PR, never merges or deploys it. Allow GitHub Actions to create pull requests; workflow-token PRs may require manual validation. Existing Hugging Face workflows and allowlists remain unchanged. README and AGENTS are already allowlisted and their navigation edits may appear in the next scheduled export; the new package is not automatically exported. This PR does not publish to Hugging Face.

[Repository licence](../../LICENSE); linked sources and third-party material retain their own rights. No current legal verification, semantic model run, live MCP/RAG service, answer-generation or real user outcomes are established here.

This folder is linked from the restored existing resource-pack overview. Root README and AGENTS already link to that overview; their source bytes are retained to preserve the older pack’s source-identity contract.

## Retired navigation path

The legacy `RAG-and-Prompts/ReadMe.md` forwarding page was retired in the repository rationalisation. Use the [current resource-pack overview](../README.md) instead. The historical source-selection exclusion is scoped to the exact existing inventory revision; it is not a current exclusion or an ingestion source. The original pinned inventory, selected sources, chunks, evaluation fixtures and floors remain unchanged. If the obsolete path or any unreviewed candidate reappears, current eligibility validation requires review.
