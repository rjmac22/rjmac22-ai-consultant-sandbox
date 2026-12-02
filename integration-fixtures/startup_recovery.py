"""Startup barrier for the existing single-worker provider queue.

Caller is the protected supervisor, not a worker or public request. It must
verify the signed reservation, upstream lease and exclusive process ownership
before calling. Never call generic recovery on an unresolved execution.
"""
from queue_recovery import recover_claimed


def resume_existing(client, *, reservation, receipt_secret, clock,
                    connection_factory=None):
    """Recover the one authorised assignment; do not claim or execute work.

    Reservation is a trusted, already verified mapping supplied by the caller.
    A held result requires reconciliation, not invocation of generic recovery.
    Only the original existing outbox is allowed to acknowledge the result.
    """
    if not isinstance(reservation, dict) or set(reservation) != {
        'assignment_id', 'task_id', 'worker_id', 'prompt_sha256'
    } or reservation['worker_id'] != client.worker_id:
        return 'held'
    store = client.store
    with store.transaction():
        rows = store.list_recoverable()
        if len(rows) != 1:
            return 'held'
        row = rows[0]
        if (row['assignment_id'], row['task_id'], row['worker_id'], row['attempt']) != (
            reservation['assignment_id'], reservation['task_id'],
            reservation['worker_id'], 1
        ) or row['state'] != 'EXECUTING' or store.list_outbox(['PENDING']):
            return 'held'
    status = recover_claimed(store, **reservation, receipt_secret=receipt_secret,
                             clock=clock, connection_factory=connection_factory)
    if status != 'result_ready':
        return 'held'
    # Do not call client.recover(), run_once(), fetch() or the handler here.
    # A failed acknowledgement remains durable for the existing outbox.
    return 'acknowledged' if client.flush_outbox() == 1 else 'result_ready'
