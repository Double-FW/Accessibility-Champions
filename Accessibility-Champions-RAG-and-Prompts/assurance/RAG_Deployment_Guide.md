# Cloud and MCP deployment guide

Status: implementation guidance, not a deployed server.

1. Clone the Git repository with history; install the pinned ingestion dependency and follow the README checks. Select an approved source revision and verify rights.
2. Import the JSONL chunk records into a staging index. Store text, search_text, metadata and provenance; keep embeddings and model configuration separately. Choose a vector/lexical store and embedding model appropriate to the languages, cost, privacy and context limits.
3. Configure task routing, hybrid retrieval, reranking, neighbour expansion, citation rendering and trusted answer governance. Do not index evaluation questions or prompt examples as evidence.
4. Expose retrieval through an authenticated application API or MCP adapter. A minimal logical contract accepts a query, task hint and bounded result count; returns ranked chunk IDs, canonical source locations, text, metadata and index generation. The adapter must not grant action permissions. No actual endpoint or protocol-specific server is supplied here.
5. Use the actual deployment identity, least privilege and access checks on all returned records; if combining private corpora, segregate and filter before retrieval. Encrypt where appropriate, minimise logs, set retention and deletion with the owner and restrict access to traces. Do not upload disability-related personal records simply because they are useful for a query.
6. Run offline and end-to-end evaluations; document version, reviewers, residual limits, failure handling and sign-off. Keep the previous validated index available for rollback.
7. Check repository source freshness before refreshing; replace obsolete records atomically after a successful staged import. Publish the deployed revision and freshness status to consumers. A weekly GitHub workflow proposes regenerated files; it does not deploy or update any running service.
