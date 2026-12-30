# Retrieval baseline — Accessibility-Champions

Source pin: `2400a998f98557c5892ae69219196a3f154be76a`. 6 selected sources, 117 chunks in 1 compressed JSONL shard(s); 1 soft-target oversize chunks retained intact, 5 sources lack YAML frontmatter. See manifest for source-by-source metadata gaps. All remain review-only.

V1 development measured top-five chunk-hit floor: 15/28. V2 uses separate mandatory evidence groups. V1 and v2 use the same questions, not independently sampled evaluations.

## Development

| Engine | Any hit@5 | Recall@5 | Complete@5 | MRR@10 | Paired complete@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| bm25 | 53.6% | 53.6% | 53.6% | 0.410 | 28.6% |
| fielded_lexical | 60.7% | 60.7% | 60.7% | 0.465 | 28.6% |
| lexical_fusion | 53.6% | 53.6% | 53.6% | 0.438 | 28.6% |

28 evidence-bearing and two unavailable cases; explicit answer decisions: zero.

## Challenge

| Engine | Any hit@5 | Recall@5 | Complete@5 | MRR@10 | Paired complete@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| bm25 | 50.0% | 31.2% | 12.5% | 0.417 | 0.0% |
| fielded_lexical | 50.0% | 31.2% | 12.5% | 0.450 | 0.0% |
| lexical_fusion | 50.0% | 31.2% | 12.5% | 0.438 | 0.0% |

8 evidence-bearing and two unavailable cases; explicit answer decisions: zero.

Observed floors are regression diagnostics, not targets or release criteria. The public challenge set is small. Complete evidence scores reflect initial, incomplete judgements; unjudged passages may be relevant. No model inference, answer generation, actual abstention, runtime permissions, conformance or participant outcomes evaluated. Run python eval_v2.py --json /tmp/rag-eval.json for full per-case rankings and slices.

Environment: Python 3.12 and PyYAML 6.0.3. Existing repository tests run independently; only synthetic fixtures and local preview/export checks, no real publication.
