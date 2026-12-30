import sys,json,unittest,tempfile,shutil
from pathlib import Path
from unittest.mock import patch
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P))
import build_reference as b
import eval_retrieval as e
import chunk_sources as c
class SharedContract(unittest.TestCase):
    def test_shard_integrity(self):
        m=json.loads((P/'chunk_manifest.json').read_text())
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            (path/'chunk_manifest.json').write_text(json.dumps(m))
            for shard in m['shards']:shutil.copy(P/shard['path'],path/shard['path'])
            self.assertEqual(len(e.load_chunks(path/'chunk_manifest.json')),m['chunk_count'])
            m['shards'][0]['decoded_sha256']='0'*64
            (path/'chunk_manifest.json').write_text(json.dumps(m))
            with self.assertRaises(ValueError):e.load_chunks(path/'chunk_manifest.json')
    def test_new_candidate_requires_review(self):
        original=b.candidates('HEAD')
        with patch.object(b,'candidates',return_value=original|{'new-domain/unreviewed-new-guide.md'}):
            with self.assertRaises(ValueError):b.build('HEAD')
            self.assertFalse(b.freshness('HEAD'))
    def test_retired_navigation_is_reviewed_only_at_pinned_revision(self):
        old=json.loads((P/'Source_Inventory.json').read_text())
        legacy='RAG-and-Prompts/ReadMe.md'
        # Check the committed historical inventory (not a regenerated corpus).
        self.assertIn(legacy,b.CONFIG['historical_reviewed_exclusions'][old['source_revision']])
        self.assertNotIn(legacy,b.CONFIG['reviewed_exclusions'])
        current=b.candidates('HEAD')
        self.assertNotIn(legacy,current)
        self.assertFalse((b.ROOT/legacy).exists())
        self.assertEqual(old,b.build(old['source_revision']))
        self.assertTrue(b.freshness('HEAD'))
        # Reintroduction is a new eligibility change, not a silent exclusion.
        with patch.object(b,'candidates',return_value=current|{legacy}):
            with self.assertRaises(ValueError):b.build('HEAD')
    def test_nonmapping_yaml(self):
        # Unsupported non-mapping metadata fails rather than upgrading status.
        with self.assertRaises(ValueError):c.split_frontmatter(['---','- draft','---'])
    def test_exact_record_id_search(self):
        import eval_v2 as v
        chunk=dict(chunk_id='a',source_id='src',canonical_record_id=None,record_ids=['LGIRS-9.9'],text='test',search_text='test',title='test',heading_path=['test'])
        other=dict(chunk,chunk_id='b',record_ids=[],text='LGIRS 9.9',search_text='LGIRS 9.9')
        self.assertEqual(v.FieldedLexical([other,chunk]).retrieve('LGIRS-9.9',2)[0],'a')
if __name__=='__main__':unittest.main()
