# Accessibility Champions reference and activity resources

Start with [activities and example prompts](Programme_Management_Activities_and_Prompts.md) for eight activities and sixteen illustrative prompts. Use the [RAG reference](RAG_Reference.md) or retrieve the relevant owning source with its context. [Source coverage](Source_Coverage.md) lists the 7 selected sources, exact revision, byte/blob hashes and heading lookup.

Source revision: `2400a998f98557c5892ae69219196a3f154be76a`. Prepared 2026-12-20. This edition uses current selected MIT source material while preserving original source dates and third-party boundaries. Earlier reference editions remain in Git history. No separate source-copy folder, implemented workflow, audience study or programme outcome is claimed.

Canonical files outside this folder remain the authoring sources. When one changes, regenerate the three reference files with `python scripts/rag_reference.py --repository Double-FW/Accessibility-Champions --source-commit SOURCE_COMMIT --prepared YYYY-MM-DD` from the repository root, using the exact commit containing those source bytes. The dataset export checks that selected-source hashes and complete compiled bodies still match before publication. A stale reference must be refreshed; it is not silently labelled current.

Use the [retrieval assurance package](assurance/README.md) as an alternative pinned, review-only retrieval view. Do not index its chunks alongside the compiled reference as independent evidence.
