"""Offline integration candidate for the existing single-worker durable queue.

Run before generic crash recovery, only under an exclusive protected supervisor.
Trusted caller supplies the original signed reservation's identity and digest,
clock and separately authorised receipt secret. This does not grant authority,
settle cost or make the legacy queue a production broker. Unresolved jobs must
remain held; never fall through to its ordinary re-execution policy.
"""
import hashlib
import json
import math
import re

from client import encode_task
from transport import recover_once


def recover_claimed(store, assignment_id, task_id, worker_id, prompt_sha256,
                    receipt_secret, *, clock, connection_factory=None):
    """Recover only the original executing assignment into its existing outbox.

    No POST, no new claim, no quota release. The caller must own exclusive
    recovery and verify the upstream lease/authorization separately. A version
    check prevents overwriting a concurrently updated local assignment.
    """
    if not isinstance(prompt_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', prompt_sha256):
        return 'blocked'

    def matches(row):
        if not row or (row['assignment_id'], row['task_id'], row['worker_id'],
                       row['attempt'], row['state']) != (assignment_id, task_id, worker_id, 1, 'EXECUTING'):
            return False
        now = clock()
        lease = row['lease_expires_at']
        if not math.isfinite(now) or not math.isfinite(lease) or now >= lease:
            return False
        task = store.get_task(task_id)
        return bool(task and task['state'] == 'running' and not row['error']
                    and row['output'] is None and not store.get_tombstone(task_id)
                    and not store.get_outbox_for(assignment_id, 'complete')
                    and not store.get_outbox_for(assignment_id, 'fail'))

    with store.transaction():
        row = store.get_assignment(assignment_id)
        if not matches(row):
            return 'blocked'
        try:
            payload = json.loads(row['payload'])
            if type(payload) is not dict or set(payload) != {'prompt'}:
                return 'blocked'
            prompt = payload['prompt']
            encode_task(task_id, prompt)
            if hashlib.sha256(prompt.encode('utf-8')).hexdigest() != prompt_sha256:
                return 'blocked'
        except (ValueError, TypeError, KeyError):
            return 'blocked'

    result = recover_once(task_id, prompt, receipt_secret,
                          connection_factory=connection_factory)
    if result['status'] != 'complete':
        return 'unresolved'
    with store.transaction():
        current = store.get_assignment(assignment_id)
        if not matches(current) or current != row:
            return 'blocked'
        store.update_assignment(assignment_id, state='RESULT_READY', output=result)
        store.enqueue_outbox(assignment_id=assignment_id, task_id=task_id,
                             kind='complete', payload={'result': result},
                             idempotency_key=f'{assignment_id}:complete')
    return 'result_ready'
