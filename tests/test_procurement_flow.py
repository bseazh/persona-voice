import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/agent'))
from procurement_flow import ProcurementFlow, SupplierAnswer

class FlowTests(unittest.TestCase):
    def test_next_question_skips_multiple_answers_and_deferred(self):
        f=ProcurementFlow()
        result=f.record([SupplierAnswer(field='model',quote='1600',status='answered'),
            SupplierAnswer(field='application',quote='不知道',status='deferred')], 'u1','1600。工况不知道')
        self.assertEqual(result['next_field'],'dimensions')
        self.assertEqual(f.slots['model']['source_message_id'],'u1')

    def test_paraphrases_and_missing_sources_do_not_advance(self):
        f=ProcurementFlow()
        a=SupplierAnswer(field='price',quote='90万元含税',status='answered')
        self.assertEqual(f.record([a],'u1','多少钱？')['status'],'invalid_evidence')
        self.assertEqual(f.slots,{})

    def test_partial_stays_open_and_correction_replaces_with_source(self):
        f=ProcurementFlow()
        f.record([SupplierAnswer(field='model',quote='1600',status='partial')],'u1','1600')
        r=f.record([SupplierAnswer(field='model',quote='不是1600，是2100',status='answered')],'u2','不是1600，是2100')
        self.assertEqual(r['next_field'],'application')
        self.assertEqual(f.slots['model']['source_message_id'],'u2')
