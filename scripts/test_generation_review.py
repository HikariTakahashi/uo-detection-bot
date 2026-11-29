import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'services/decoder'), str(ROOT/'experiments/laya/luna_decoder')]
import generate
import generation_review
import runtime
import synthetic
from adaptive.common import atomic, read
from test_candidate_inference import Registry, execute


class GenerationReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.manual = self.state/'manual'
        self.enterContext(patch.object(generation_review, 'MANUAL_TEMPLATES', self.manual))
        self.enterContext(patch.object(generation_review, 'APPROVALS', self.state/'approvals'))
        self.policy = {'synthetic_recipes':['x9'], 'daily_jobs':3}
        self.enterContext(patch.object(synthetic, 'policy', return_value=self.policy))
        self.registry = Registry(self.state/'registry')
        self.service = runtime.Runtime(self.state/'current', 'image',
            predict=lambda route, value: {'suspected': True} if route == 'detect' else {'label':'other','units':0},
            execute=execute, fixed=lambda text,words: {'candidates':[], 'literal_units':0})
        self.service.snapshot = lambda: ('a'*64, self.registry)

    def review(self, text, key='b', created=100):
        return self.service.analyze({'text':text,'words':['うお'],'revision':'d'*64,
                                     'review_key':key*64, 'review_created':created})

    def test_closed_codes_and_ordinary_message(self):
        self.registry = Registry(self.state/'registry', ['hex-or-x9'])
        # An 18-digit identifier is rejected by the installed hex decoder.
        self.assertEqual(self.review('987654321012345678')['review_code'], 1)
        # Unusable restored text, with no decoder family to prepare.
        self.assertEqual(self.review('\x00')['review_code'], 2)
        result = self.review('EXAMPLE_EVENT_CLOSED')
        self.assertEqual(result['review_code'], 3)
        self.assertEqual(self.review('おはようございます')['label'], 'other')
        self.assertNotIn('review_code', self.review('おはようございます'))
        family = result['families'][0]
        item = read(self.state/'discovery'/(family+'.json'))
        manual = {**item,'samples':['example'],'cases':[{'text':'one','expected':'two'},
                  {'text':'bad','expected':None}],'public_synthetic_approved':True}
        atomic(self.manual/(family+'.json'), manual)
        self.assertEqual(self.review('EXAMPLE_EVENT_CLOSED')['review_code'], 0)
        manual['cases'][0]['text'] = 'example'  # A shared sample cannot also be the independent test.
        atomic(self.manual/(family+'.json'), manual)
        self.assertEqual(self.review('EXAMPLE_EVENT_CLOSED')['review_code'], 3)

    def test_explicit_decoder_rejection_differs_from_execution_failure(self):
        self.registry = Registry(self.state/'registry', ['x9'])
        self.assertEqual(self.review('x9:INVALID')['review_code'], 1)
        def unavailable(*args, **kwargs):
            raise TimeoutError()
        self.service.execute = unavailable
        self.assertEqual(self.review('x9:INVALID')['review_code'], 0)

    def test_quota_then_submission_owner_and_duplicate(self):
        text = synthetic.encode('x9', 'original')
        family = self.review(text)['families'][0]
        job_path = self.state/'jobs'/(family+'.json')
        sent = []
        def relay(path, method='GET', value=None):
            if method == 'POST':
                sent.append(value)
            return {'send_enabled':True, 'status':'SENT'}
        for i in range(3):
            atomic(self.state/'jobs'/f'prior-{i}.json', {'state':'submitted','submitted_at':10})
        version = generation_review.version(self.state)
        generate.advance(self.state, self.manual, 'image', relay, self.policy, now=200)
        self.assertNotEqual(generation_review.version(self.state), version)
        self.assertEqual(self.review(text)['review_code'], 5)
        self.assertEqual(self.review(text, 'c')['review_code'], 5)
        self.assertEqual(sent, [])
        generate.advance(self.state, self.manual, 'image', lambda *args: {'send_enabled':False},
                         self.policy, now=86410)
        self.assertEqual(self.review(text)['review_code'], 0)  # Offline is not quota.
        generate.advance(self.state, self.manual, 'image', relay, self.policy, now=86420)
        self.assertEqual(self.review(text)['review_code'], 0)
        self.assertEqual(self.review(text, 'c')['review_code'], 4)
        generate.advance(self.state, self.manual, 'image', relay, self.policy, now=86430)
        self.assertEqual(len(sent), 1)
        self.assertNotIn('b'*64, str(sent))
        job = read(job_path)
        del job['source_review']
        atomic(job_path, job)
        self.assertEqual(self.review(text, 'c', created=86421)['review_code'], 4)
        self.assertEqual(self.review(text, created=10)['review_code'], 0)

    def test_existing_unreadable_shape_does_not_need_a_second_model_vote(self):
        text = 'EXAMPLE_EVENT_CLOSED'
        item = runtime.candidate(text, True)
        self.registry.records = [{'id':'decoder','family':item['family'],
                                  'selector':item['selector'],'code':'test'}]
        self.service.execute = lambda *args, **kwargs: {'values':[{'error':None,'value':None}]}
        self.service.predict = lambda *args: {'suspected':False}
        self.assertEqual(self.review(text)['review_code'], 1)

    def test_pending_family_beats_exhausted_alternative(self):
        family = self.review(synthetic.encode('x9', 'sample'))['families'][0]
        def code():
            return generation_review.decision(self.state, [family, 'legacy'], [], 'c'*64, 100, ['legacy'])
        self.assertEqual(code(), 0)
        job_path = self.state/'jobs'/(family+'.json')
        job = {'state':'submitted','source_review':'d'*64}
        atomic(job_path, job)
        self.assertEqual(code(), 0)  # POST attempted, relay receipt still unknown.
        atomic(job_path, {**job, 'confirmed':True})
        self.assertEqual(code(), 4)
        self.assertFalse(self.review('あいう')['unknown'])

    def test_infrastructure_hold_and_estimation_remain_separate(self):
        for status in ('budget', 'invalid', 'cycle'):
            with self.subTest(status=status), patch.object(runtime, 'explore', return_value={'status':status}):
                self.assertEqual(self.review('data')['review_code'], 0)
        with patch.object(self.service, 'queue_unknown', return_value={'state':'queued'}):
            result = self.review('EXAMPLE_EVENT_CLOSED')
            self.assertIn('estimation', result)
            self.assertNotIn('review_code', result)
