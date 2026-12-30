"""Faithful export and guarded publication tests with no live dataset writes."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import champions_hf_common as common
import export_huggingface as exporter
import publish_huggingface as publisher

class ChampionsSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base/'repo'
        self.repo.mkdir()
        cfg = common.load_config(ROOT)
        for name in cfg['files'] + ['LICENSE']:
            result = subprocess.run(['git', '-C', str(ROOT), 'show', 'HEAD:' + name], capture_output=True)
            if result.returncode:
                if name in cfg['required_files']: self.fail('Required source absent: ' + name)
                continue
            (self.repo/name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo/name).write_bytes(result.stdout)
        shutil.copytree(ROOT/'huggingface', self.repo/'huggingface')
        self.git('init', '-q'); self.git('config', 'user.name', 'Test fixture')
        self.git('config', 'user.email', 'test@example.invalid'); self.commit()
        self.out = self.base/'export'
    def git(self, *args): return common.git(self.repo, *args)
    def commit(self):
        self.git('add', '.'); self.git('commit', '--allow-empty', '-qm', 'Fixture')
    def build(self): return exporter.build(self.repo, self.out)
    def rows(self, name): return [json.loads(x) for x in (self.out/name).read_text().splitlines()]

    def test_documents_and_sections_reproduce_exact_source_bytes(self):
        self.build()
        for row in self.rows('documents.jsonl'):
            self.assertEqual(row['text'].encode(), self.git('show', 'HEAD:' + row['source_path']))
            joined = ''.join(x['text'] for x in self.rows('knowledge_chunks.jsonl') if x['source_path'] == row['source_path'])
            if row['source_path'] in common.load_config(self.repo)['document_only_files']:
                self.assertEqual(joined, '')
            else:
                self.assertEqual(joined, row['text'])

    def test_metadata_licence_warnings_and_status_remain_visible(self):
        report = self.build()
        agent = next(x for x in self.rows('documents.jsonl') if x['source_path'] == 'AGENTS.md')
        original = exporter.metadata(self.git('show', 'HEAD:AGENTS.md').decode())
        self.assertEqual(agent['declared_source_license'], str(original.get('license', 'not_declared_in_document_front_matter')))
        self.assertEqual(agent['source_status'], str(original.get('status', 'see_source')))
        if original.get('license') == 'NOASSERTION':
            self.assertTrue(any('NOASSERTION' in w for w in report['source_warnings']))
        self.assertEqual((self.out/'LICENSE').read_bytes(), self.git('show', 'HEAD:LICENSE'))

    def test_headings_fences_and_parent_context(self):
        text = '---\nstatus: draft\n---\n# Parent\n## One\n```md\n## Example only\n```\n# Second parent\n## Two\nBody\n'
        parts = exporter.sections(text)
        self.assertEqual(''.join(x[2] for x in parts), text)
        self.assertEqual(len(parts), 5)
        self.assertEqual(parts[-1][-1], ['Second parent', 'Two'])
        self.assertIn('Example only', parts[2][2])

    def test_output_is_repeatable(self):
        self.build(); before = {p.name:p.read_bytes() for p in self.out.iterdir()}
        self.build(); self.assertEqual(before, {p.name:p.read_bytes() for p in self.out.iterdir()})

    def test_new_unapproved_and_untracked_material_stays_out(self):
        (self.repo/'not-approved.md').write_text('Not approved'); self.commit()
        (self.repo/'private-notes.md').write_text('Untracked private')
        self.build()
        data = (self.out/'documents.jsonl').read_text()
        self.assertNotIn('not-approved.md', data); self.assertNotIn('Untracked private', data)

    def test_missing_network_guide_blocks_export(self):
        (self.repo/'CAN_Connecting_Accessibility_Champions_Networks.md').unlink()
        self.commit()
        with self.assertRaises(ValueError): self.build()

    def test_current_reference_uses_mit_and_includes_public_programme_sources(self):
        self.build();docs=self.rows('documents.jsonl')
        rag=next(r for r in docs if r['source_path']==exporter.RAG)
        self.assertEqual(rag['source_temporal_scope'],'support_pack_at_pinned_source_revision')
        self.assertTrue(rag['embedded_snapshot_commit'])
        self.assertEqual(exporter.metadata(rag['text'])['license'], 'MIT')
        self.assertNotIn('CC-BY-4.0',rag['text'])
        self.assertIn('## S005 — CAN_Connecting_Accessibility_Champions_Networks.md',rag['text'])
        self.assertIn('## S006 — Programme_Operating_and_Reporting_Map.md',rag['text'])
        self.assertIn('license: mit', (self.out/'README.md').read_text())
        self.assertNotIn('license: other', (self.out/'README.md').read_text())
        self.assertNotIn('CC-BY-4.0', (self.out/'LICENSE_NOTICES.md').read_text())
        provenance=json.loads((self.out/'provenance.json').read_text())
        self.assertTrue(provenance['rag_reference_validated'])
        self.assertEqual(provenance['rag_snapshot_metadata']['source_file_count'], 7)
        self.assertIn('## S007 — Champions_Resource_Map.md', rag['text'])
        self.assertTrue(any(row['source_path'] == 'Champions_Resource_Map.md' for row in self.rows('knowledge_chunks.jsonl')))
        self.assertFalse(provenance['operational_approval_claimed'])
        self.assertFalse(provenance['external_sources_fetched'])

    def test_context_and_prompt_labels_remain_with_sections(self):
        self.build()
        rows = self.rows('knowledge_chunks.jsonl')
        prompt = next(r for r in rows if r['source_path'].endswith('Programme_Management_Activities_and_Prompts.md') and 'Example prompt 1' in r['text'])
        self.assertIn('illustrative', prompt['record_type'])
        self.assertIn('AGENTS.md', prompt['required_context_paths'])
        self.assertIn('CAN_Connecting_Accessibility_Champions_Networks.md', prompt['required_context_paths'])
        self.assertTrue(prompt['source_document_intro'])
        self.assertTrue(any(r['source_path']=='Programme_Operating_and_Reporting_Map.md' and 'not_adopted' in r['record_type'] for r in rows))

    def test_duplicate_metadata_and_unexpected_licence_block(self):
        with self.assertRaises(ValueError): exporter.metadata('---\nstatus: draft\nstatus: approved\n---\n')
        (self.repo/'AGENTS.md').write_text('---\nlicense: Unreviewed\n---\n# Changed')
        self.commit()
        with self.assertRaises(ValueError): self.build()

    def test_missing_required_and_changed_licence_block(self):
        (self.repo/'AGENTS.md').unlink(); self.commit()
        with self.assertRaises(ValueError): self.build()
        self.git('reset', '--hard', 'HEAD~1')
        (self.repo/'LICENSE').write_text('Unapproved new terms'); self.commit()
        with self.assertRaises(ValueError): self.build()

    def test_wrong_source_or_destination_and_output_location_block(self):
        for target in ('', 'GarethFW/accessible-chatbots', 'GarethFW/AVMSD_delivery_and_evidence_repository'):
            with self.assertRaises(ValueError): common.destination(target)
        cfg_path = self.repo/'huggingface/export-config.json'
        cfg = json.loads(cfg_path.read_text()); cfg['source_repository'] = 'Someone/Else'; cfg_path.write_text(json.dumps(cfg))
        with self.assertRaises(ValueError): self.build()
        with self.assertRaises(ValueError): exporter.build(self.repo, self.repo/'export')

    def test_private_source_blocked(self):
        response = Mock(); response.read.return_value = json.dumps({'full_name':common.SOURCE, 'private':True, 'visibility':'private'}).encode()
        response.__enter__ = Mock(return_value=response); response.__exit__ = Mock(return_value=False)
        with patch.object(common.urllib.request, 'urlopen', return_value=response):
            with self.assertRaises(ValueError): common.public_source()

    def test_noop_first_publish_and_destination_protection(self):
        self.build(); api=Mock(); api.repo_info.return_value.sha='read-destination-revision'
        def same(**kw): return str(self.out/kw['filename'])
        result=publisher.publish(self.out, 'fake-test-token', api=api, download=same, check_public=lambda:None)
        self.assertIn('No changes', result); api.create_commit.assert_not_called()
        from huggingface_hub.errors import EntryNotFoundError
        def empty(**kw): raise EntryNotFoundError('Missing test file')
        publisher.publish(self.out, 'fake-test-token', api=api, download=empty, check_public=lambda:None)
        args=api.create_commit.call_args.kwargs
        self.assertEqual(args['repo_id'], 'GarethFW/Accessibility_Champions_Networks')
        self.assertEqual(args['parent_commit'], 'read-destination-revision')
        self.assertEqual({x.path_in_repo for x in args['operations']}, set(common.MANAGED))
        self.assertNotIn('.gitattributes', {x.path_in_repo for x in args['operations']})
        api.create_repo.assert_not_called(); api.update_repo_settings.assert_not_called()

    def test_missing_token_tampering_and_foreign_provenance_block(self):
        self.build(); api=Mock(); api.repo_info.return_value.sha='head'
        with self.assertRaises(ValueError): publisher.publish(self.out, '', check_public=lambda:None)
        foreign=self.base/'foreign.json'; foreign.write_text(json.dumps({'source_repository':'Another/Source'}))
        def wrong(**kw): return str(foreign if kw['filename']=='provenance.json' else self.out/kw['filename'])
        with self.assertRaises(ValueError): publisher.publish(self.out, 'fake', api=api, download=wrong, check_public=lambda:None)
        (self.out/'README.md').write_text('Tampered export')
        with self.assertRaises(ValueError): publisher.publish(self.out, 'fake', api=api, download=wrong, check_public=lambda:None)

    def test_change_report_distinguishes_removals_and_revision_only_changes(self):
        delta=publisher.changes_between([{'id':'removed','text':'x'}, {'id':'same','text':'x','source_commit':'old'}],
                                        [{'id':'added','text':'y'}, {'id':'same','text':'x','source_commit':'new'}])
        self.assertEqual(delta, {'added':['added'], 'removed':['removed'], 'updated':[]})

    def test_workflow_matches_this_repository_and_preset_destination(self):
        import yaml
        workflow=yaml.load((ROOT/'.github/workflows/huggingface-sync.yml').read_text(), Loader=yaml.BaseLoader)
        self.assertIn("github.repository == 'Double-FW/Accessibility-Champions'", workflow['jobs']['publish']['if'])
        self.assertIn('workflow_dispatch', workflow['on'])
        self.assertEqual(common.load_config(ROOT)['destination_dataset'], 'GarethFW/Accessibility_Champions_Networks')


    def test_source_drift_blocks_stale_compiled_reference(self):
        self.build()
        path=self.repo/'README.md'
        path.write_text(path.read_text()+'\nA newly authored clarification.\n');self.commit()
        with self.assertRaisesRegex(ValueError,'Selected source changed'):
            self.build()

    def test_compiled_body_tampering_blocks_export(self):
        self.build()
        path=self.repo/exporter.RAG
        path.write_text(path.read_text()+'\nUnsupported replacement claim.\n');self.commit()
        with self.assertRaisesRegex(ValueError,'Compiled reference'):
            self.build()

if __name__ == '__main__': unittest.main()
