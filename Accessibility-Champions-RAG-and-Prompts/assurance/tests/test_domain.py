import sys,json,unittest,re,hashlib
from pathlib import Path
from urllib.parse import unquote
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P))
import build_reference as b
import chunk_sources as c
import eval_retrieval as e
import eval_v2 as v
class Domain(unittest.TestCase):
 def setUp(self):
  self.inv=json.loads((P/'Source_Inventory.json').read_text())
  self.chunks=e.load_chunks(P/'chunk_manifest.json')
 def test_owned_identifiers(self):
  expected={
   'ASSESSMENT_CRITERIA.md':{f'AMM-D{d}-{i:02}' for d in range(1,7) for i in range(1,7)}|{f'AMM-D{d}-L{i}' for d in range(1,7) for i in range(1,6)},
   'ASSESSMENT_RUNBOOK.md':{f'A{i:02}' for i in range(1,9)},
   'CONFLICT_REGISTER.md':{f'CF{i:02}' for i in range(1,9)},
   'EXTERNAL_MODEL_COVERAGE.md':{f'EX{i:02}' for i in range(1,5)},
   'SOURCE_REGISTER.md':{f'DF{i:02}' for i in range(1,16)}|{f'DF{i:02}-A' for i in [3,6,7,10,12,13]}}
  engine=v.FieldedLexical(self.chunks)
  for path,want in expected.items():
   rows=[x for x in self.chunks if x['source_path']==path]
   if not rows:continue
   found=[rid for x in rows for rid in x['owned_record_ids']]
   self.assertEqual(set(found),want)
   self.assertEqual(len(found),len(want))
   for rid in want:
    top=engine.retrieve(rid,5)
    self.assertTrue(any(x['chunk_id'] in top and rid in x['owned_record_ids'] for x in rows),rid)
 def test_criterion_context_and_crosswalk_not_owning(self):
  for x in self.chunks:
   if x['source_path']=='ASSESSMENT_CRITERIA.md' and x['owned_record_ids']:
    self.assertEqual(x['source_context']['required_companion']['heading'],'How to make a decision')
    # Keep complete table headers and original cells.
    self.assertIn('| --- |',x['text'])
    self.assertIn('draft_for_practitioner_pilot',x['status'])
   if x['source_path'] in ('DOUBLE_FW_DELIVERY_CROSSWALK.md','WORKED_ASSESSMENT_EXAMPLES.md'):
    self.assertFalse(x['owned_record_ids'])
 def test_current_maturity_source_map(self):
  if not self.inv['source_repository'].endswith('AI-Accessibility-Maturity-Model'):return
  f=b.ROOT/'AI-AMM-RAG-and-Prompts/RAG_Current_Source_Map.md'
  data=f.read_text()
  rows=re.findall(r'\| (AMM-C\d+) \| \[[^\]]+\]\(([^)]+)\) \| `([a-f0-9]{64})`',data)
  self.assertEqual(len(rows),24)
  mapping={}
  for sid,path,digest in rows:
   source=(f.parent/unquote(path)).resolve()
   self.assertTrue(source.is_relative_to(b.ROOT))
   self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),digest,sid)
   mapping[sid]=source.relative_to(b.ROOT).as_posix()
  for s in self.inv['sources']:
   self.assertEqual(mapping[s['id']],s['path'])
 def test_typography_status_and_roles(self):
  for x in self.chunks:
   if x['source_path']!='Accessible_Typography_for_UX_and_Brand_Systems.md':continue
   self.assertEqual(x['status_source_key'],'content_status')
   self.assertEqual(x['status'],'source_based_synthesis_with_editorial_normalisation')
   self.assertEqual(x['declared_metadata']['source_characteristics.normative_standard'],False)
   self.assertEqual(x['declared_metadata']['source_characteristics.independently_peer_reviewed_as_a_collection'],False)
   self.assertEqual(len(x['declared_metadata']['authors']),4)
   self.assertEqual(x['approval_status'],'unknown')
   self.assertIn('not a normative standard',x['source_context']['qualification'])
 def test_examples_and_templates_are_not_observed_evidence(self):
  for x in self.chunks:
   if x['source_path'].startswith('templates/') or x['source_path'].endswith('Programme-Design-Runbook-Template.md'):
    self.assertIn('blank',x['authority'].lower())
   if x['source_path']=='WORKED_ASSESSMENT_EXAMPLES.md':
    self.assertIn('fictional',x['authority'].lower())
   if 'Intuit-Accessibility-Champions/README' in x['source_path']:
    self.assertIn('attributed',x['authority'].lower())
 def test_exclusions_and_legacy_sources(self):
  for x in self.chunks:
   self.assertNotIn(x['source_path'],b.CONFIG['reviewed_exclusions'])
   self.assertFalse(any(x['source_path'].startswith(p) for p in b.CONFIG['candidate_excluded_prefixes']))
   self.assertNotIn('/Sources/',x['source_path'])
  if self.inv['source_repository'].endswith('Accessibility-Champions'):
   for sid,path in [('S001','Accessibility-Champions-Network-Guidance.md'),('S005','CAN_Connecting_Accessibility_Champions_Networks.md'),('S006','Programme_Operating_and_Reporting_Map.md'),('S007','Champions_Resource_Map.md')]:
    self.assertTrue(any(x['source_id']==sid and x['source_path']==path for x in self.chunks))
   self.assertTrue((b.ROOT/'Accessibility-Champions-RAG-and-Prompts/README.md').is_file())
 def test_duplicate_yaml_key_rejected(self):
  with self.assertRaises(ValueError):c.split_frontmatter(['---','status: draft','status: approved','---'])
if __name__=='__main__':unittest.main()
