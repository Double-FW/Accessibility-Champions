import sys,json,unittest,copy
from pathlib import Path
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P))
import build_reference as b
import chunk_sources as c
import eval_retrieval as e
class Checks(unittest.TestCase):
 def setUp(self):
  self.inv=json.loads((P/'Source_Inventory.json').read_text())
  self.chunks=e.load_chunks(P/'chunk_manifest.json')
  self.texts={x['chunk_id']:e.norm(x['text']) for x in self.chunks}
 def test_integrity(self):
  self.assertEqual(b.build(self.inv['source_revision']),self.inv)
  self.assertTrue(b.freshness('HEAD'))
  self.assertEqual(len(self.chunks),len({x['chunk_id'] for x in self.chunks}))
  cache={}
  for x in self.chunks:
   key=x["source_path"]
   if key not in cache:cache[key]=b.git('show',x['source_revision']+':'+x['source_path']).decode().splitlines()
   raw=cache[key]
   self.assertEqual(x['text'],'\n'.join(raw[x['line_start']-1:x['line_end']]))
   self.assertEqual(x['selection_role'],'review_only')
 def test_corrupt_provenance(self):
  inv=copy.deepcopy(self.inv);inv['sources'][0]['git_blob']='bad'
  with self.assertRaises(SystemExit):c.build(b.ROOT,inv,400,3200)
 def test_duplicate_source(self):
  inv=copy.deepcopy(self.inv);inv['sources'].append(inv['sources'][0]);inv['source_count']+=1
  with self.assertRaises(SystemExit):c.build(b.ROOT,inv,400,3200)
 def test_metadata(self):
  with self.assertRaises(ValueError):c.split_frontmatter(['---','status: draft'])
 def test_routes(self):
  routes=json.loads((P/'task_routing.json').read_text());known={s['id']:s['path'] for s in self.inv['sources']}
  self.assertTrue(routes)
  for row in routes:
   self.assertFalse(row['unresolved_paths'])
   for s in row['start_with']:self.assertEqual(known[s['source_id']],s['path'])
 def test_anchors(self):
  for file in ['eval_questions.json','eval_holdback.json']:
   qs=json.loads((P/file).read_text())['questions'];self.assertEqual(e.validate(qs,self.chunks,self.texts),[])
  bad=copy.deepcopy(qs[0]);bad['evidence'][0]['phrase']='missing-unique-evidence-zz'
  self.assertTrue(e.validate([bad],self.chunks,self.texts))
  with self.assertRaises(ValueError):e.score(qs,self.chunks,self.texts,lambda q,k:['not-a-chunk'],[5])
 def test_invalid_schema(self):
  bad=copy.deepcopy(self.chunks);bad[0]["source_revision"]="wrong"
  with self.assertRaises(ValueError):c.validate_records(bad,self.inv)
 def test_duplicate_chunk(self):
  self.assertTrue(e.validate([],self.chunks+[self.chunks[0]],self.texts))
if __name__=='__main__':unittest.main()
