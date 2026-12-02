"""Offline contract probes for quota-consuming provider jobs.

These tests use the existing fake coordinator and durable client, never a real
provider. They do not establish production admission or distributed dedup.
"""
import tempfile
import unittest
from offline_reliability import FaultInjector, StateStoreError, TaskState, TransientCoordinatorError
from offline_reliability.errors import NonRetryableTaskError
from .support import Harness

class SingleAttemptProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.injector = FaultInjector(seed=1)
        self.h = Harness(self.tmp.name, crash_policy='fail', fault_injector=self.injector)
        self.injector.clock = self.h.clock
    def tearDown(self):
        self.h.close()
        self.tmp.cleanup()
    def test_result_commit_failure_never_reexecutes_single_attempt(self):
        h = self.h
        h.add_task('provider-1', max_attempts=1)
        self.injector.fail_next('store.enqueue_outbox', StateStoreError('synthetic result commit failure'))
        self.assertEqual(h.client.run_once().status, 'store_error')
        self.assertEqual(h.calls, ['provider-1'])
        self.injector.reset()
        h.reopen(crash_policy='fail')
        h.client.flush_outbox()
        self.assertEqual(h.coordinator.task('provider-1').state, TaskState.FAILED.value)
        self.assertEqual(h.client.run_once().status, 'idle')
        self.assertEqual(h.calls, ['provider-1'])
    def test_receipt_delivery_recovers_without_new_inference(self):
        h = self.h
        h.add_task('provider-2', max_attempts=1)
        self.injector.fail_every('outbox.send', 1, TransientCoordinatorError('synthetic receipt outage'))
        self.assertEqual(h.client.run_once().status, 'result_ready')
        self.injector.reset()
        h.reopen(crash_policy='fail')
        due = h.store.list_outbox()[0]['next_attempt_at']
        h.clock.advance(max(0,due-h.clock.now()))
        self.assertEqual(h.client.flush_outbox(), 1)
        self.assertEqual(h.calls, ['provider-2'])
        self.assertEqual(h.coordinator.task('provider-2').state, TaskState.COMPLETED.value)
    def test_unknown_provider_outcome_is_nonretryable(self):
        h = self.h
        def unknown(assignment):
            h.calls.append(assignment.task_id)
            raise NonRetryableTaskError('provider_outcome_unknown')
        h.reopen(crash_policy='fail',handler=unknown)
        h.add_task('provider-3',max_attempts=1)
        h.client.run_once()
        self.assertEqual(h.coordinator.task('provider-3').state, TaskState.FAILED.value)
        self.assertEqual(h.client.run_once().status, 'idle')
        self.assertEqual(h.calls,['provider-3'])
    def test_fail_policy_alone_does_not_prevent_new_assignment(self):
        h = self.h
        h.add_task('provider-4',max_attempts=2)
        self.injector.fail_next('store.enqueue_outbox',StateStoreError('synthetic result commit failure'))
        self.assertEqual(h.client.run_once().status,'store_error')
        self.injector.reset()
        h.reopen(crash_policy='fail')
        h.client.flush_outbox()
        self.assertEqual(h.coordinator.task('provider-4').state,TaskState.PENDING.value)
        h.client.run_once()
        self.assertEqual(h.calls,['provider-4','provider-4'])
