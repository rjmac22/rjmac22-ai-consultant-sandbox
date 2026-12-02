"""Fault-injected acknowledgement correlation using the existing durable queue."""
import tempfile
import unittest
from unittest.mock import patch
from offline_reliability.models import Receipt
from tests.support import Harness
from offline_reliability import FaultInjector, StateStoreError


class ReceiptCorrelationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fault = FaultInjector(seed=5)
        self.h = Harness(self.tmp.name, fault_injector=self.fault, lease_seconds=120)
        self.addCleanup(self.h.close)
        self.fault.clock = self.h.clock
        self.h.add_task('t1', max_attempts=1)
        self.a = self.h.client.fetch().assignment
        # Leave a durable completion pending despite a successful remote write.
        self.fault.fail_next('store.update_outbox', StateStoreError('synthetic interruption'))
        self.assertEqual(self.h.client.process(self.a).status, 'result_ready')
        self.fault.reset()
        self.entry = self.h.store.get_outbox_for(self.a.assignment_id, 'complete')
        self.assertEqual(self.entry['state'], 'PENDING')

    def assert_rejected(self, receipt):
        with patch.object(self.h.coordinator, 'complete', return_value=receipt):
            self.assertEqual(self.h.client.flush_outbox(), 0)
        self.assertEqual(self.h.store.get_outbox(self.entry['id'])['state'], 'PENDING')
        self.assertEqual(self.h.store.get_assignment(self.a.assignment_id)['state'], 'RESULT_READY')
        self.assertIsNone(self.h.store.get_tombstone('t1'))
        self.assertEqual(self.h.calls, ['t1'])

    def test_wrong_assignment(self):
        self.assert_rejected(Receipt('wrong', 't1', 'completed', 'completed', attempt=1))

    def test_wrong_task(self):
        self.assert_rejected(Receipt(self.a.assignment_id, 'wrong', 'completed', 'completed', attempt=1))

    def test_valid_replay_recovers(self):
        self.assertEqual(self.h.client.flush_outbox(), 1)
        self.assertEqual(self.h.store.get_outbox(self.entry['id'])['state'], 'DONE')
        self.assertEqual(self.h.calls, ['t1'])
