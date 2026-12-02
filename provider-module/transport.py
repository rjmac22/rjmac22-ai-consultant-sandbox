"""Single-attempt HTTPS transport, callable only inside an authorised broker.

No scheduling, credential storage, or launch authority. Caller must hold a
committed reservation, enforce entitlement and obtain a scoped credential.
"""
import http.client
import re
import ssl
import time

from client import MAX_RESPONSE, decode_result, encode_task

HOST = 'command-gateway.macleanr95.workers.dev'
PATH = '/v1/task'


def submit_once(task_id, prompt, secret, *, connection_factory=None, clock=time.monotonic):
    body = encode_task(task_id, prompt)
    if type(secret) is not str or re.fullmatch(r'[a-f0-9]{64}', secret) is None:
        raise ValueError('invalid scoped credential')
    def unknown(reason):
        return {'id': task_id, 'status': 'unknown', 'reason': reason, 'retry': False}
    deadline = clock() + 90
    conn = None
    try:
        factory = connection_factory or http.client.HTTPSConnection
        conn = factory(HOST, port=443, timeout=60, context=ssl.create_default_context())
        conn.request('POST', PATH, body=body, headers={
            'Authorization': 'Bearer ' + secret,
            'Content-Type': 'application/json', 'Accept': 'application/json',
            'Accept-Encoding': 'identity', 'Connection': 'close',
        })
        # No redirect or retry. Deadline checks supplement socket timeouts;
        # the protected supervisor must enforce the actual total deadline.
        response = conn.getresponse()
        if clock() >= deadline:
            return unknown('deadline')
        if response.status not in (200, 502):
            return unknown('http_status')
        if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
            return unknown('response_encoding')
        if response.getheader('Content-Type', '').split(';', 1)[0].strip().lower() != 'application/json':
            return unknown('response_type')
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
        return decode_result(task_id, response.status, bytes(chunks))
    except (OSError, http.client.HTTPException, ValueError):
        return unknown('transport_uncertain')
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
