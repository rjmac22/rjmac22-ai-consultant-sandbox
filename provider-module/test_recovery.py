import hashlib
import http.client
import json
import unittest
from test_framing import Connection, GOOD
from transport import HOST, recover_once
from scoped_credential import load_receipt_credential, CredentialUnavailable, RECEIPT_CREDENTIAL_NAME, CREDENTIAL_NAME
from pathlib import Path
import tempfile


class RecordingConnection(Connection):
    def request(self, *args, **kwargs):
        super().request(*args, **kwargs)
        self.request_args = args
        self.request_kwargs = kwargs


class RecoveryTests(unittest.TestCase):
    def exchange(self, raw=GOOD, status=200, extra=b'', length=None):
        wire = (f'HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\n'.encode()
                + b'Content-Length: ' + str(len(raw) if length is None else length).encode()
                + b'\r\n' + extra + b'\r\n' + raw)
        conn = RecordingConnection(wire)
        def factory(host, **kwargs):
            self.assertEqual(host, HOST)
            self.assertEqual(kwargs['port'], 443)
            self.assertTrue(kwargs['context'].check_hostname)
            return conn
        result = recover_once('test', 'hello 🌍', 'b'*64, connection_factory=factory)
        self.assertEqual(conn.requests, 1)
        self.assertEqual(conn.request_args, ('GET', '/v1/receipt/test'))
        self.assertIsNone(conn.request_kwargs['body'])
        headers = conn.request_kwargs['headers']
        self.assertEqual(headers['Authorization'], 'Bearer ' + 'b'*64)
        self.assertEqual(headers['X-Task-SHA256'], hashlib.sha256('hello 🌍'.encode()).hexdigest())
        self.assertNotIn('Content-Type', headers)
        self.assertFalse(result['retry'])
        return result

    def test_complete(self):
        self.assertEqual(self.exchange()['status'], 'complete')

    def test_unresolved_revoked_and_redirect(self):
        for code in (401, 404, 409, 503, 302):
            with self.subTest(code=code):
                self.assertEqual(self.exchange(status=code)['status'], 'unknown')

    def test_corrupt_wrong_id_missing_usage(self):
        for raw in (b'{', GOOD.replace(b'"test"', b'"other"'), GOOD.replace(b'"neurons": 3', b'"bad": 3')):
            self.assertEqual(self.exchange(raw)['status'], 'unknown')

    def test_incomplete_and_ambiguous_framing(self):
        self.assertEqual(self.exchange(length=len(GOOD)+1)['reason'], 'response_framing')
        self.assertEqual(self.exchange(extra=b'Content-Type: text/html\r\n')['reason'], 'response_type')

    def test_unknown_provider_result(self):
        raw=json.dumps({'id':'test','status':'unknown','retry':False}).encode()
        self.assertEqual(self.exchange(raw,502)['status'], 'unknown')

    def test_preflight_no_request(self):
        def forbidden(*args, **kwargs):
            self.fail('invalid input reached transport')
        for tid,prompt,secret in [('../bad','hello','b'*64),('test','\ud800','b'*64),('test','hello','bad')]:
            with self.assertRaises(ValueError):
                recover_once(tid,prompt,secret,connection_factory=forbidden)

    def test_dedicated_credential_no_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = root/CREDENTIAL_NAME
            task.write_text('a'*64)
            task.chmod(0o400)
            with self.assertRaises(CredentialUnavailable):
                load_receipt_credential(directory)
            receipt = root/RECEIPT_CREDENTIAL_NAME
            receipt.write_text('b'*64)
            receipt.chmod(0o400)
            self.assertEqual(load_receipt_credential(directory),'b'*64)
            receipt.chmod(0o444)
            with self.assertRaises(CredentialUnavailable):
                load_receipt_credential(directory)
