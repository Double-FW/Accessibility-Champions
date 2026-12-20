import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import eval_v2 as e

def c(id, text, authority="guidance"):
    return dict(chunk_id=id, source_id=id, text=text, search_text=text,
                title=text, heading_path=[text], canonical_record_id=id,
                authority=authority, status="draft", selection_role="review_only")

def a(id, text, **meta):
    return dict(source_id=id, phrase=text, metadata=meta)

def q(id="q", groups=None, response="complete"):
    return dict(id=id, family=id, category="qualification", perspective="designer",
                question="Find support " + id, response=response, lenses=["Interpretable"],
                groups=groups if groups is not None else [
                    dict(id="first", alternatives=[a("A","relevant alpha"),a("C","alternative gamma")]),
                    dict(id="second", alternatives=[a("B","necessary beta")])],
                misleading=[a("D","proposal")], must=["Preserve scope."])

class V2(unittest.TestCase):
    def setUp(self):
        self.chunks=[c("A","relevant alpha"),c("B","necessary beta"),c("C","alternative gamma"),c("D","proposal","candidate proposal")]

    def test_complete_and_alternative(self):
        e.validate({"development":[q()]},self.chunks)
        row=e.score([q()],self.chunks,lambda query,k:["C","B"],(1,5))[0]
        self.assertEqual(row["complete@1"],0)
        self.assertEqual(row["complete@5"],1)
        self.assertEqual(row["recall@1"],0.5)

    def test_hit_not_complete(self):
        row=e.score([q()],self.chunks,lambda query,k:["A","D","C"],(1,5))[0]
        self.assertEqual(row["hit@5"],1)
        self.assertEqual(row["complete@5"],0)
        self.assertEqual(row["misleading@5"],1)
        self.assertEqual(row["missing_groups_at_5"],["second"])
        self.assertEqual(row["failure_at_5"],"mandatory_evidence_missing")

    def test_unknown_decision(self):
        case=q(groups=[],response="unavailable")
        case["category"]="no_answer"
        e.validate({"development":[case]},self.chunks)
        row=e.score([case],self.chunks,lambda query,k:[],(1,5))[0]
        self.assertIsNone(row["decision_correct"])
        self.assertNotIn("hit@5",row)
        row=e.score([case],self.chunks,lambda query,k:{"ids":[],"decision":"complete"},(1,5))[0]
        self.assertFalse(row["decision_correct"])
        row=e.score([case],self.chunks,lambda query,k:{"ids":[],"decision":"unavailable"},(1,5))[0]
        self.assertTrue(row["decision_correct"])

    def test_bad_metadata(self):
        case=q(groups=[dict(id="first",alternatives=[a("A","relevant",status="approved")])])
        with self.assertRaises(ValueError):
            e.validate({"development":[case]},self.chunks)

    def test_cross_split_family(self):
        first=q(); second=q("q2");second["family"]=first["family"]
        with self.assertRaises(ValueError):
            e.validate({"development":[first],"challenge":[second]},self.chunks)

    def test_bad_ranking(self):
        for result in (["A","A"],["Z"],{"ids":["A"],"decision":"approved"}):
            with self.assertRaises(ValueError):
                e.score([q()],self.chunks,lambda query,k:result,(1,5))

    def test_invalid_anchor(self):
        case=q();case["groups"][0]["alternatives"][0]["phrase"]="not present"
        with self.assertRaises(ValueError):
            e.validate({"development":[case]},self.chunks)

    def test_misleading_overlap(self):
        case=q();case["misleading"]=[a("A","relevant")]
        with self.assertRaises(ValueError):
            e.validate({"development":[case]},self.chunks)

    def test_fielded_and_fusion_determinism(self):
        for engine in [e.FieldedLexical(self.chunks),e.ConservativeFusion(self.chunks)]:
            first=engine.retrieve("relevant alpha",3)
            self.assertEqual(first,engine.retrieve("relevant alpha",3))
            self.assertEqual(len(first),len(set(first)))

if __name__=="__main__": unittest.main()
