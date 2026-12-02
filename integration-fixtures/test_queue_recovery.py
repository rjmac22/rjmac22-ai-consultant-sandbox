"""Tests against the pinned reviewed reliability queue and real HTTP parser."""
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch

from offline_reliability import FaultInjector, StateStoreError
from tests.support import Harness
from client import MODEL
from transport import submit_once
from test_framing import Connection
from queue_recovery import recover_claimed


class QueueRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fault = FaultInjector(seed=4)
        self.h = Harness(self.tmp.name, crash_policy='fail', handler=self.handler,
                         fault_injector=self.fault, lease_seconds=120)
        self.addCleanup(self.h.close)
        self.fault.clock = self.h.clock
        self.prompt = 'synthetic recovery test'
        self.digest = hashlib.sha256(self.prompt.encode()).hexdigest()
        self.posts = self.gets = 0
        self.body = {'id': 't1', 'status': 'complete', 'model': MODEL,
                     'answer': 'synthetic durable result',
                     'usage': {'prompt_tokens': 2, 'completion_tokens': 3, 'neurons': 1.5}}
        self.h.add_task('t1', {'prompt': self.prompt}, max_attempts=1)
        self.a = self.h.client.fetch().assignment
        # Simulate a provider result received, followed by local transaction failure.
        self.fault.fail_next('store.enqueue_outbox', StateStoreError('synthetic interruption'))
        self.assertEqual(self.h.client.process(self.a).status, 'store_error')
        self.assertEqual(self.posts, 1)
        self.fault.reset()
        self.h.reopen(crash_policy='fail', auto_recover=False)
        self.assertEqual(self.h.store.get_assignment(self.a.assignment_id)['state'], 'EXECUTING')

    def wire(self, body, status=200):
        raw = json.dumps(body).encode()
        return Connection(f'HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n\r\n'.encode()+raw)

    def handler(self, assignment):
        self.posts += 1
        return submit_once(assignment.task_id, assignment.payload['prompt'], 'a'*64,
                           connection_factory=lambda *a, **k: self.wire(self.body))

    def get(self, *args, **kwargs):
        self.gets += 1
        conn = self.wire(self.body)
        original = conn.request
        def request(method, path, **kw):
            self.assertEqual((method, path), ('GET', '/v1/receipt/t1'))
            self.assertEqual(kw['headers']['X-Task-SHA256'], self.digest)
            self.assertEqual(kw['headers']['Authorization'], 'Bearer '+'b'*64)
            self.assertIsNone(kw['body'])
            original(method, path, **kw)
        conn.request = request
        return conn

    def recover(self, **kw):
        params = dict(assignment_id=self.a.assignment_id, task_id='t1', worker_id=self.h.worker_id,
                      prompt_sha256=self.digest, receipt_secret='b'*64, clock=self.h.clock.now,
                      connection_factory=self.get)
        params.update(kw)
        return recover_claimed(self.h.store, **params)

    def test_restart_recovery_and_existing_ack(self):
        self.assertEqual(self.recover(), 'result_ready')
        self.assertEqual(self.recover(), 'blocked')
        self.assertEqual(self.h.client.flush_outbox(), 1)
        self.assertEqual(self.h.coordinator.task('t1').state, 'completed')
        self.assertEqual(self.h.store.list_outbox()[0]['state'], 'DONE')
        self.assertEqual((self.posts, self.gets), (1, 1))

    def test_wrong_identity_digest_and_expiry(self):
        for overrides in ({'task_id':'t2'}, {'worker_id':'other'}, {'prompt_sha256':'f'*64}):
            self.assertEqual(self.recover(**overrides), 'blocked')
        self.h.clock.advance(121)
        self.assertEqual(self.recover(), 'blocked')
        self.assertEqual((self.posts, self.gets), (1, 0))

    def test_unresolved_retains_executing(self):
        self.body = {'id':'t1', 'status':'unknown', 'retry':False}
        self.assertEqual(self.recover(), 'unresolved')
        self.assertEqual(self.h.store.list_outbox(), [])
        self.assertEqual(self.h.store.get_assignment(self.a.assignment_id)['state'], 'EXECUTING')
        self.assertEqual(self.posts, 1)

    def test_recovery_commit_failure_rolls_back(self):
        with patch.object(self.h.store, 'enqueue_outbox', side_effect=StateStoreError('synthetic')):
            with self.assertRaises(StateStoreError):
                self.recover()
        self.assertEqual(self.h.store.get_assignment(self.a.assignment_id)['state'], 'EXECUTING')
        self.assertEqual(self.h.store.list_outbox(), [])
        self.assertEqual(self.recover(), 'result_ready')
        self.assertEqual((self.posts,self.gets), (1,2))

    def test_changed_row_during_read_rejected(self):
        def changed(*a, **kw):
            self.h.store.update_assignment(self.a.assignment_id, state='DONE')
            return self.get(*a, **kw)
        self.assertEqual(self.recover(connection_factory=changed), 'blocked')
        self.assertEqual(self.h.store.list_outbox(), [])
        self.assertEqual(self.posts, 1)

    def test_expired_during_read_rejected(self):
        def expired(*a, **kw):
            self.h.clock.advance(121)
            return self.get(*a, **kw)
        self.assertEqual(self.recover(connection_factory=expired), 'blocked')
        self.assertEqual(self.h.store.list_outbox(), [])
        self.assertEqual(self.posts, 1)
