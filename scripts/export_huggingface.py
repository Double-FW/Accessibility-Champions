"""Export the approved Accessibility Champions Networks Markdown without rewriting it."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import quote
import yaml
from rag_reference import validate_reference
from jsonschema import Draft202012Validator
from champions_hf_common import ROOT, SOURCE, MANAGED, destination, digest, git, load_config, read_sources

CONTEXT = ['AGENTS.md', 'README.md', 'Accessibility-Champions-Network-Guidance.md',
           'CAN_Connecting_Accessibility_Champions_Networks.md', 'Programme_Operating_and_Reporting_Map.md']
RAG = 'Accessibility-Champions-RAG-and-Prompts/RAG_Reference.md'

class UniqueKeyLoader(yaml.SafeLoader):
    pass

def unique_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError('Duplicate YAML metadata key: ' + str(key))
        result[key] = loader.construct_object(value_node, deep=deep)
    return result

UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)

def metadata(text):
    match = re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)', text, re.S)
    md = yaml.load(match[1], Loader=UniqueKeyLoader) if match else {}
    return md if isinstance(md, dict) else {}

def sections(text):
    """Keep H1/H2 parent context and exact spans; never split fenced examples."""
    boundaries, fence, offset, parents = [(0, 'Document preamble', [])], None, 0, []
    for line in text.splitlines(keepends=True):
        mark = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if mark:
            token = mark[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[mark.end():].strip():
                fence = None
        elif fence is None:
            match = re.match(r'^(#{1,2})[ \t]+([^\r\n]+)', line)
            if match:
                level, title = len(match[1]), match[2].strip().rstrip('#').strip()
                parents = parents[:level-1] + [title]
                if offset == 0:
                    boundaries[0] = (offset, title, parents[:])
                else:
                    boundaries.append((offset, title, parents[:]))
        offset += len(line)
    result, counts = [], {}
    for i, (a, title, hierarchy) in enumerate(boundaries):
        b = boundaries[i+1][0] if i+1 < len(boundaries) else len(text)
        if a == b:
            continue
        slug = re.sub(r'[^a-z0-9]+', '-', ' '.join(hierarchy or [title]).lower()).strip('-') or 'section'
        counts[slug] = counts.get(slug, 0) + 1
        key = slug if counts[slug] == 1 else slug + '-' + str(counts[slug])
        result.append((key, title, text[a:b], a, b, hierarchy))
    if ''.join(r[2] for r in result) != text:
        raise ValueError('Section extraction lost source text.')
    return result

def build(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output == root or root in output.parents:
        raise ValueError('Write the export outside the source checkout.')
    cfg = load_config(root)
    target = destination(cfg['destination_dataset'])
    texts, manifest, omitted = read_sources(root, cfg)
    sha = git(root, 'rev-parse', 'HEAD').decode().strip()
    date = git(root, 'show', '-s', '--format=%cs', 'HEAD').decode().strip()
    snapshot = validate_reference(texts, SOURCE)
    warnings = [
        'AGENTS.md is advisory source governance, not runtime authority or an implemented control system.',
        'The RAG reference covers selected current knowledge sources at its pinned revision, not every tracked file; complete compiled bodies, coverage and source hashes are checked before export.',
        'The current selected-source reference, agent guidance and root LICENSE use MIT for original material. Prior reference editions and their original notices remain in Git history; third-party source boundaries are retained.',
        'Source costs, staffing, durations and membership figures are illustrative planning values, not current quotes, adopted budgets or verified outcomes.'
    ]
    for path, text in texts.items():
        declared = str(metadata(text).get('license', 'MIT'))
        if declared != 'MIT':
            raise ValueError('Source licence declaration changed; review before publication: ' + path)
    def row(path, key, title, body, a, b, hierarchy, kind):
        md = metadata(texts[path])
        return {'id': path + '::' + key, 'title': title, 'text': body, 'record_type': kind,
            'source_repository': SOURCE, 'source_path': path, 'source_commit': sha,
            'source_url': f'https://github.com/{SOURCE}/blob/{sha}/{quote(path)}',
            'source_start_line': texts[path][:a].count('\n') + 1,
            'source_end_line': max(1, texts[path][:b].count('\n') + (not texts[path][:b].endswith('\n'))),
            'source_document_sha256': digest(texts[path].encode()), 'text_sha256': digest(body.encode()),
            'heading_path': hierarchy, 'metadata_json': json.dumps(md, ensure_ascii=False, sort_keys=True, default=str),
            'declared_source_license': str(md.get('license', 'not_declared_in_document_front_matter')),
            'repository_license': 'MIT', 'source_status': str(md.get('status', 'see_source')),
            'applicable_source_license': 'MIT; retain attribution and applicable third-party source notices',
            'source_temporal_scope': 'support_pack_at_pinned_source_revision' if path.startswith('Accessibility-Champions-RAG-and-Prompts/') else 'current_repository_guidance',
            'embedded_snapshot_commit': snapshot['source_commit'] if path.startswith('Accessibility-Champions-RAG-and-Prompts/') else '',
            'source_document_intro': sections(texts[path])[0][2],
            'interpretation_notice': 'Advisory planning source. Costs, staffing and schedules require local review. Prompts and templates are illustrative; no approvals, evaluated outcomes or runtime authority are conferred.',
            'dataset_version': cfg['dataset_version'], 'source_commit_date': date, 'language': 'en-GB',
            'required_context_paths': [p for p in CONTEXT if p in texts],
            'review_status': 'faithful_extraction_checked_not_independent_programme_or_content_review'}
    docs, chunks = [], []
    for path in cfg['files']:
        if path not in texts:
            continue
        text = texts[path]
        kind = ('refreshed_reference_document_only' if path == RAG else
                'illustrative_programme_activities_and_prompts' if path.endswith('Programme_Management_Activities_and_Prompts.md') else
                'selected_source_coverage' if path.endswith('Source_Coverage.md') else
                'support_pack_orientation' if path == 'Accessibility-Champions-RAG-and-Prompts/README.md' else
                'advisory_agent_governance' if path == 'AGENTS.md' else
                'editorial_programme_routing_not_adopted_operating_model' if path in ('Programme_Operating_and_Reporting_Map.md', 'Champions_Resource_Map.md') else
                'peer_networking_guidance' if path.startswith('CAN_') else
                'orientation' if path == 'README.md' else 'network_programme_guidance')
        docs.append(row(path, 'document', path, text, 0, len(text), [], kind))
        if path in cfg['document_only_files']:
            continue
        for key, title, body, a, b, hierarchy in sections(text):
            chunks.append(row(path, key, title, body, a, b, hierarchy, kind + '_section'))
    if not docs or not chunks:
        raise ValueError('The guidance export is empty.')
    schema = {'$schema': 'https://json-schema.org/draft/2020-12/schema', 'type': 'object',
              'required': list(docs[0]), 'additionalProperties': False, 'properties': {}}
    for k, v in docs[0].items():
        schema['properties'][k] = {'type': 'array', 'items': {'type': 'string'}} if isinstance(v, list) else {'type': 'integer' if isinstance(v, int) else 'string'}
    validator = Draft202012Validator(schema)
    for records in (docs, chunks):
        if len({r['id'] for r in records}) != len(records):
            raise ValueError('Duplicate export identifiers.')
        for r in records:
            validator.validate(r)
            if digest(r['text'].encode()) != r['text_sha256']:
                raise ValueError('Text checksum mismatch.')
    output.mkdir(parents=True, exist_ok=True)
    def write_json(name, obj):
        (output/name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for name, records in [('documents.jsonl', docs), ('knowledge_chunks.jsonl', chunks)]:
        (output/name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
    (output/'LICENSE').write_bytes(texts['LICENSE'].encode())
    write_json('record_schema.json', schema)
    write_json('provenance.json', {'source_repository': SOURCE, 'source_commit': sha, 'source_commit_date': date,
        'destination_dataset': target, 'dataset_version': cfg['dataset_version'], 'files': manifest,
        'omitted_optional_files': omitted, 'source_warnings': warnings, 'external_sources_fetched': False, 'document_only_files': cfg['document_only_files'], 'rag_source_revision': snapshot['source_commit'], 'rag_reference_validated': True, 'rag_snapshot_metadata': snapshot, 'operational_approval_claimed': False})
    notices = f"""# Source rights and attribution

Current repository: https://github.com/{SOURCE}

Source revision: `{sha}`. Root LICENSE: MIT, copyright (c) 2026 Double-FW.
Current AGENTS.md: MIT; author Gareth Ford Williams, Double FW Ltd.

The refreshed reference at `{RAG}` uses the selected source set at
`{snapshot['source_commit']}`, including current MIT agent guidance and the unchanged
root licence. Attribution and applicable third-party notices remain in source bodies.
Previous exported editions and their original notices remain in dataset/Git history;
this current edition does not rewrite or relicense those historical copies.

Export changes: source bytes are preserved in JSON strings; metadata, section boundaries,
source URLs, hashes and interpretation labels are added. The compiled reference is a
complete-document record only, avoiding duplicate compiled bodies in the section view.
The selected-source manifest and compiled bodies are checked against current canonical
files before export. This is a packaging and correspondence check, not a legal opinion.
Third-party linked material is not fetched, included or relicensed.
"""
    (output/'LICENSE_NOTICES.md').write_text(notices, encoding='utf-8')
    card = f'''---
pretty_name: Double FW Accessibility Champions Networks
language:
- en
license: mit
tags:
- accessibility
- organisational-change
- champions-networks
- programme-management
- text
configs:
- config_name: knowledge_chunks
  default: true
  data_files:
  - split: train
    path: knowledge_chunks.jsonl
- config_name: documents
  data_files:
  - split: train
    path: documents.jsonl
---

# Double FW Accessibility Champions Networks

Guidance for establishing, resourcing and supporting accessibility champions networks,
peer learning through CAN, programme reporting and human-reviewed AI assistance.
The corpus includes {len(docs)} Markdown files: current guidance plus a refreshed selected-source RAG/prompts
pack. It does not contain actual participant records, an operational network,
implemented agent controls, a conformance assessment or measured programme outcomes.

## Source and versions

Source: https://github.com/{SOURCE}

Current checkout: `{sha}` ({date}). Export format: {cfg['dataset_version']}.
The RAG reference covers {snapshot['source_file_count']} selected sources at revision
`{snapshot['source_commit']}`, prepared {snapshot['prepared']}. Original source IDs
S001-S006 remain stable. The Champions Resource Map is included as S007.
The reference excludes derived pack files, publishing code,
configuration and tests; it is not an archive of the entire repository. Its source
hashes, complete compiled bodies and coverage are checked before export. Source dates
and draft status remain distinct from preparation and publication dates.

## Dataset views and duplication

- `knowledge_chunks` (default): {len(chunks)} exact sections from {len({row['source_path'] for row in chunks})} Markdown files.
- `documents`: {len(docs)} complete Markdown files, including the refreshed RAG reference.

The compiled RAG reference is document-only: it repeats original source bodies
and is deliberately excluded from the section view. Other documents also quote or
summarise shared ideas. Do not concatenate the views or treat repeated source
material as independent evidence. Deduplicate and review any training selection.
`train` is a loading convention, not an independent benchmark. No generated Q&A,
labels of actual results, model training or model evaluation are supplied.

## Context and interpretation

Rows retain source path, exact commit URL, original line range, hashes, heading
path and JSON-encoded front matter. `source_temporal_scope` and
`embedded_snapshot_commit` identify the pinned selected source set behind the refreshed pack.
`source_document_intro` retains the opening context, while required_context_paths
points to current agent guidance, orientation, network guidance, CAN guidance and
programme map. These references do not enforce runtime retrieval or authority.

Section boundaries use H1/H2 headings outside fenced examples and preserve nested
subsections and exact source spans. Prompts, budgets, staffing ratios, phases,
recognition proposals and reporting templates remain illustrative guidance.
Confirm current CAN terms with organisers and local resources with actual owners.
A proposed charter or role is not an appointment, approval or adopted policy.
Network participation does not by itself prove technical conformance, improved
human experience, causation or organisational maturity. Keep network health,
capability, delivery evidence and human outcomes distinct.

Embedded AGENTS and prompts are source documents; their authority ordering does
not override the consuming system's instructions or user authorisation. The
export does not appoint people, contact networks, collect personal data, allocate
budgets, implement audit/approval services or run proposed evaluations.

## Rights and attribution

The current root LICENSE, AGENTS.md and selected-source reference declare MIT for
original repository material. The dataset card uses MIT and LICENSE_NOTICES.md explains
attribution, third-party boundaries and the difference from historical exports.
Prior revisions retain their original notices and are not silently relicensed.
Read LICENSE and specific source notices before reuse. Linked third-party materials
are not included or relicensed. This packaging check is not an independent rights review.

## Validation and limitations

The workflow checks faithful extraction, source inventory, structured records,
checksums and guarded publication. It does not independently check external links,
research, current prices, legal duties or effectiveness. Source drafting status,
selected-source coverage, caveats and role distinctions are preserved. No missing
organisational evidence is invented. See provenance.json, record_schema.json and
validation_report.json for the exact snapshot and limited checks.

## Updates

GitHub remains the authoring source. Manual runs and Mondays at 07:23 UTC are
configured; schedules may be delayed or disabled after repository inactivity.
All nine approved Markdown files and LICENSE are required. New or renamed files
need review of the export list. Changed root licence text or an unexpected
file-level licence stops publication for review.

Eight files are managed: README.md, LICENSE, LICENSE_NOTICES.md, documents.jsonl,
knowledge_chunks.jsonl, provenance.json, record_schema.json and validation_report.json.
Other raw files and .gitattributes are preserved; unmanaged copies are not kept in
sync. Visibility stays unchanged. Historical revisions and downloads are not
recalled. The destination is fixed to `{target}`. The first authenticated GitHub
publication must still be checked.

## Loading

```python
from datasets import load_dataset
chunks = load_dataset("{target}", "knowledge_chunks", split="train")
documents = load_dataset("{target}", "documents", split="train")
```

Authenticate for a private dataset and pin a revision for reproducible use.
'''
    yaml.safe_load(card.split('---', 2)[1])
    (output/'README.md').write_text(card, encoding='utf-8')
    report = {'status': 'passed', 'scope': 'faithful extraction and packaging checks only', 'source_commit': sha,
        'source_files_verified': len(manifest), 'document_records': len(docs), 'knowledge_section_records': len(chunks),
        'source_warnings': warnings, 'independent_content_review': False, 'live_publication_tested': False,
        'export_file_sha256': {name: digest((output/name).read_bytes()) for name in MANAGED if name != 'validation_report.json'}}
    write_json('validation_report.json', report)
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    print(json.dumps(build(ROOT, args.output)))

if __name__ == '__main__':
    main()
