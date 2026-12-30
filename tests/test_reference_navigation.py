"""Regression coverage for the merged plain-English and RAG assurance routes."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import rag_reference as reference


class ReferenceNavigationTests(unittest.TestCase):
    def test_both_routes_and_pinned_revision(self):
        repo = 'Double-FW/Accessibility-Champions'
        folder, _, paths = reference.settings(repo)
        files = paths + [f'{folder}/{name}' for name in ('README.md', 'RAG_Reference.md', 'Source_Coverage.md')]
        texts = {path: (ROOT / path).read_text(encoding='utf-8') for path in files}
        metadata = reference.validate_reference(texts, repo)
        orientation = texts[f'{folder}/README.md']
        self.assertIn('New to using these resources?', orientation)
        self.assertIn('four additional situations', orientation)
        self.assertIn('if your AI tool supports it', orientation)
        self.assertIn('Do not index its chunks alongside the compiled reference as independent evidence.', orientation)
        self.assertIn('See the embedded LICENSE.', texts[f'{folder}/RAG_Reference.md'])
        self.assertNotIn('for Audio Descriptions, RIGHTS.md', texts[f'{folder}/RAG_Reference.md'])
        prompt = (ROOT / folder / 'Programme_Management_Activities_and_Prompts.md').read_text()
        self.assertIn(f'**Reference source revision:** `{metadata["source_commit"]}`', prompt)
        ids = re.findall(r'\(RAG_Reference\.md#(s\d{3})\)', prompt)
        self.assertTrue(ids)
        self.assertTrue(set(ids) <= {item['id'].lower() for item in metadata['source_manifest']})
        # The two review packages have independent refresh lifecycles.
        # The route must exist without forcing their source revisions to match.
        self.assertTrue((ROOT / folder / 'assurance/README.md').is_file())

    def test_audio_render_does_not_inherit_can_example(self):
        repo = 'Double-FW/Audio-Descriptions'
        folder, _, paths = reference.settings(repo)
        # Synthetic text exercises only the shared generator's repository routing.
        outputs = reference.render(repo, {p: '# Fixture\n' for p in paths}, '0' * 40, '2000-01-01')
        self.assertIn('See the embedded LICENSE and RIGHTS.md.', outputs[f'{folder}/RAG_Reference.md'])
        self.assertNotIn('staffing and time figures', outputs[f'{folder}/RAG_Reference.md'])
        self.assertNotIn('retrieval assurance package', outputs[f'{folder}/README.md'])


if __name__ == '__main__':
    unittest.main()
