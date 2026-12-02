"""Single-attempt HTTPS transport, callable only inside an authorised broker.

No scheduling, credential storage, or launch authority. Caller must hold a
committed reservation, enforce entitlement and obtain a scoped credential.
"""
import hashlib
import http.client
import re
import ssl
import time

from client import MAX_RESPONSE, decode_result, encode_task

HOST = 'command-gateway.macleanr95.workers.dev'
PATH = '/v1/task'


def submit_once(task_id, prompt, secret, *, connection_factory=None, clock=time.monotonic):
    """Preflight errors propagate; factory and clock are trusted test hooks."""
    body = encode_task(task_id, prompt)
    return _exchange(task_id, secret, 'POST', PATH, body, {}, connection_factory, clock)


def recover_once(task_id, prompt, receipt_secret, *, connection_factory=None, clock=time.monotonic):
    """Read the receipt for the original durable task; never submit inference.

    Caller must supply the original approved ID/prompt from trusted state and
    an independently authorised receipt credential. Unknown means unresolved.
    """
    encode_task(task_id, prompt)
    digest = hashlib.sha256(prompt.encode('utf-8')).hexdigest()
    return _exchange(task_id, receipt_secret, 'GET', '/v1/receipt/' + task_id,
                     None, {'X-Task-SHA256': digest}, connection_factory, clock)


def _exchange(task_id, secret, method, path, body, extra_headers, connection_factory, clock):
    if type(secret) is not str or re.fullmatch(r'[a-f0-9]{64}', secret) is None:
        raise ValueError('invalid scoped credential')
    def unknown(reason):
        return {'id': task_id, 'status': 'unknown', 'reason': reason, 'retry': False}
    deadline = clock() + 90
    conn = None
    try:
        factory = connection_factory or http.client.HTTPSConnection
        conn = factory(HOST, port=443, timeout=60, context=ssl.create_default_context())
        conn.request(method, path, body=body, headers={
            'Authorization': 'Bearer ' + secret,
            **({'Content-Type': 'application/json'} if method == 'POST' else {}),
            'Accept': 'application/json', **extra_headers,
            'Accept-Encoding': 'identity', 'Connection': 'close',
        })
        # No redirect or retry. Deadline checks supplement socket timeouts;
        # the protected supervisor must enforce the actual total deadline.
        response = conn.getresponse()
        if clock() >= deadline:
            return unknown('deadline')
        if response.status not in (200, 502):
            return unknown('http_status')
        headers = response.getheaders()
        def values(name):
            return [v.strip().lower() for k, v in headers if k.lower() == name]
        enc = values('content-encoding')
        if enc not in ([], ['identity']):
            return unknown('response_encoding')
        types = values('content-type')
        if len(types) != 1 or not re.fullmatch(r'application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?', types[0]):
            return unknown('response_type')
        lengths = values('content-length')
        transfers = values('transfer-encoding')
        expected = None
        if transfers == ['chunked'] and not lengths:
            # The standard library validates the chunk stream; no retry.
            if not response.chunked:
                return unknown('response_framing')
        elif not transfers and len(lengths) == 1 and re.fullmatch(r'[0-9]{1,10}', lengths[0]):
            expected = int(lengths[0])
            if expected > MAX_RESPONSE:
                return unknown('response_size')
        else:
            return unknown('response_framing')
        chunks = bytearray()
        while True:
            if clock() >= deadline:
                return unknown('deadline')
            chunk = response.read1(min(8192, MAX_RESPONSE + 1 - len(chunks)))
            if clock() >= deadline:
                return unknown('deadline')
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > MAX_RESPONSE:
                return unknown('response_size')
        if expected is not None and len(chunks) != expected:
            return unknown('response_framing')
        return decode_result(task_id, response.status, bytes(chunks))
    except (OSError, http.client.HTTPException, ValueError):
        return unknown('transport_uncertain')
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                # Do not mask an already determined result with cleanup failure.
                pass
