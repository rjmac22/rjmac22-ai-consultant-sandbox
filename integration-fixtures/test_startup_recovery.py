"""Exercise the startup barrier with the existing queue's restart fixture."""
import unittest
from unittest.mock import patch
from offline_reliability import StateStoreError
from startup_recovery import resume_existing
import test_queue_recovery


class StartupRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f = test_queue_recovery.QueueRecoveryTests('test_restart_recovery_and_existing_ack')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.reservation = dict(assignment_id=self.f.a.assignment_id, task_id='t1',
                                worker_id=self.f.h.worker_id, prompt_sha256=self.f.digest)

    def resume(self, **overrides):
        args = dict(reservation=self.reservation, receipt_secret='b'*64,
                    clock=self.f.h.clock.now, connection_factory=self.f.get)
        args.update(overrides)
        c = self.f.h.client
        with patch.object(c, 'recover', side_effect=AssertionError('generic recovery forbidden')), \
             patch.object(c, 'fetch', side_effect=AssertionError('claim forbidden')), \
             patch.object(c, 'process', side_effect=AssertionError('execute forbidden')):
            return resume_existing(c, **args)

    def test_recover_and_acknowledge(self):
        self.assertEqual(self.resume(), 'acknowledged')
        self.assertEqual(self.f.h.coordinator.task('t1').state, 'completed')
        self.assertEqual(self.resume(), 'held')
        self.assertEqual((self.f.posts, self.f.gets), (1, 1))

    def test_unknown_is_held_without_generic_recovery(self):
        self.f.body = {'id':'t1', 'status':'unknown', 'retry':False}
        self.assertEqual(self.resume(), 'held')
        self.assertEqual(self.f.h.store.get_assignment(self.f.a.assignment_id)['state'], 'EXECUTING')
        self.assertEqual(self.f.h.store.list_outbox(), [])
        self.assertEqual((self.f.posts,self.f.gets), (1,1))

    def test_wrong_reservation_does_not_read(self):
        for changed in ({'worker_id':'other'}, {'assignment_id':'wrong'}, {'task_id':'wrong'}, {'prompt_sha256':'f'*64}):
            self.assertEqual(self.resume(reservation={**self.reservation, **changed}), 'held')
        self.assertEqual((self.f.posts,self.f.gets), (1,0))

    def test_failed_ack_keeps_existing_outbox(self):
        self.f.fault.fail_next('store.update_outbox', StateStoreError('synthetic ack loss'))
        self.assertEqual(self.resume(), 'result_ready')
        self.assertEqual(self.f.h.store.list_outbox()[0]['state'], 'PENDING')
        self.f.fault.reset()
        self.assertEqual(self.f.h.client.flush_outbox(), 1)
        self.assertEqual((self.f.posts,self.f.gets), (1,1))
