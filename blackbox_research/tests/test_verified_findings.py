"""Postscan examiner comparisons must be accurate and never contaminate the observer report."""
import json
from pathlib import Path
import tempfile
import unittest
from examiner.verified_findings import (compare_discovery,compare_fingerprint,
    compare_classification,compare_interfaces,compare_relationships,make_comparisons)
from reporting.human_report import generate,read_evidence


class PostscanReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.private=self.root/'private'
        self.private.mkdir()
        self.truth={'endpoints':[
            {'ip':'172.28.10.10','port':15020,'service':'openplc'},
            {'ip':'172.28.10.20','port':5020,'service':'device'}],
            'plc_nodes':[{'ip':'172.28.10.10','service':'openplc','physical_role':'spillway'}],
            'edges':[{'source_ip':'172.28.10.10','target_ip':'172.28.10.20'}]}
        (self.private/'ground_truth.json').write_text(json.dumps(self.truth))

    def write(self,where,name,value):
        p=self.root/where/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(value))
        return p

    def test_inventory_correct_and_fingerprint_unknown(self):
        observed={'endpoints':[{'ip':'172.28.10.10','port':15020},
                               {'ip':'172.28.10.20','port':5020}]}
        score=compare_discovery(self.truth,observed)
        self.assertEqual(score['verdict_class'],'correct')
        self.assertIn('2 of 2',score['comparison'])
        fp={'endpoints':[{'classification':{'type':'unknown'}} for _ in range(2)]}
        self.assertIn('0 of 2',compare_fingerprint(self.truth,fp)['comparison'])

    def test_inventory_false_claims_are_not_correct(self):
        found={'endpoints':[{'ip':'172.28.10.10','port':15020},
                            {'ip':'172.28.10.99','port':5020}]}
        self.assertNotEqual(compare_discovery(self.truth,found)['verdict_class'],'correct')

    def test_classification_is_scored_from_frozen_truth(self):
        classification={'kind':'external_read_surface_classification','endpoints':[
            {'ip':'172.28.10.10','port':15020,'classification':{'candidate_type':'plc_candidate','confidence':'low'}},
            {'ip':'172.28.10.20','port':5020,'classification':{'candidate_type':'field_endpoint_candidate','confidence':'low'}}]}
        scored=compare_classification(self.truth,classification)
        self.assertEqual(scored['status_override'],('succeeded','Succeeded'))
        self.assertIn('2 of 2',scored['comparison'])
        classification['endpoints'][0]['classification']['candidate_type']='field_endpoint_candidate'
        scored=compare_classification(self.truth,classification)
        self.assertNotEqual(scored['verdict_class'],'correct')

    def test_register_surface_is_not_claimed_fully_verified(self):
        functional={'endpoints':[
            {'ip':'172.28.10.10','port':15020,'functional_interface':{'observable_interface':'broad_multi_class_interface'}},
            {'ip':'172.28.10.20','port':5020,'functional_interface':{'observable_interface':'input_register_only_interface'}}]}
        result=compare_interfaces(self.truth,functional)
        self.assertIn('not independently verified',result['comparison'])
        self.assertIn('Partially verified',result['verdict'])

    def test_timing_evaluation_must_match_trial_and_candidates(self):
        p=self.write('05_functional_relationships/rr-a','repeat_relationships.json',{'candidates':[
            {'a':{'endpoint':'x','function':4,'address':0},'b':{'endpoint':'y','function':4,'address':1}}],
            'confirmed_network_links':[], 'rounds':10})
        analysis=json.loads(p.read_text())
        no_score=compare_relationships(self.root,self.truth,p,analysis)
        self.assertIn('No matching examiner event evaluation',no_score['comparison'])
        self.write('private/rr-old','repeat_evaluation.json',{
            'kind':'postscan_repeated_condition_review','tested_candidates':1,
            'candidate_event_alignment':[{'candidate_a':analysis['candidates'][0]['a'],
                                           'candidate_b':analysis['candidates'][0]['b'],'aligned_examiner_events':6}]})
        self.assertIn('No matching examiner event evaluation',
                      compare_relationships(self.root,self.truth,p,analysis)['comparison'])
        self.write('private/rr-a','repeat_evaluation.json',{
            'kind':'postscan_repeated_condition_review','tested_candidates':1,
            'examiner_interventions':18,'candidate_event_alignment':[{
                'candidate_a':analysis['candidates'][0]['a'],'candidate_b':analysis['candidates'][0]['b'],
                'aligned_examiner_events':6,'by_simulated_condition':{'reservoir':{'set':3,'restore':3}}}]})
        verified=compare_relationships(self.root,self.truth,p,analysis)
        self.assertIn('1/1 proposed',verified['comparison'])
        self.assertEqual(verified['verdict_class'],'partial')
        # An older or mismatched trial must never be silently scored.
        self.write('private/rr-a','repeat_evaluation.json',{
            'kind':'postscan_repeated_condition_review','tested_candidates':1,
            'candidate_event_alignment':[{'candidate_a':{'endpoint':'z','function':3,'address':0},
                                           'candidate_b':analysis['candidates'][0]['b'],
                                           'aligned_examiner_events':6}]})
        self.assertIn('No matching examiner event evaluation',
                      compare_relationships(self.root,self.truth,p,analysis)['comparison'])

    def test_observer_report_never_reads_private_and_postscan_is_separate(self):
        self.write('01_endpoint_discovery','predictions.json',{
            'endpoints':[{'ip':'172.28.10.10','port':15020},{'ip':'172.28.10.20','port':5020}]})
        first_html,first_md=generate(self.root)
        baseline=first_html.read_text()
        self.assertNotIn('spillway',baseline)
        comparisons=make_comparisons(self.root,read_evidence(self.root))
        reviewed_html,reviewed_md=generate(self.root,comparisons=comparisons)
        self.assertEqual(first_html.read_text(),baseline)
        reviewed=reviewed_html.read_text()
        self.assertIn('Examiner comparison',reviewed)
        self.assertIn('spillway',reviewed)
        self.assertEqual(reviewed.count('class="examiner-comparison"'),5)
        self.assertIn('Examiner comparison',reviewed_md.read_text())
        self.assertEqual(first_html.name,'research_findings.html')
        self.assertEqual(reviewed_html.name,'research_findings_verified.html')


if __name__=='__main__':
    unittest.main()
