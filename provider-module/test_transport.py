import json
import ssl
import unittest
from transport import HOST, PATH, submit_once
from client import MODEL

SECRET = 'a' * 64
GOOD = json.dumps({'id':'test','status':'complete','model':MODEL,'answer':'ok',
                   'usage':{'prompt_tokens':1,'completion_tokens':2,'neurons':3}}).encode()

class Response:
    def __init__(self, body=GOOD, status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = {'Content-Type':'application/json'} if headers is None else headers
        self.headers['Content-Length'] = str(len(body))
    def getheaders(self):
        return list(self.headers.items())
    def read1(self, size):
        result, self.body = self.body[:size], self.body[size:]
        return result

class Connection:
    def __init__(self, response, fail=False):
        self.response, self.fail = response, fail
        self.requests = []
        self.closed = False
    def request(self, *args, **kwargs):
        self.requests.append((args, kwargs))
        if self.fail:
            raise TimeoutError('private detail')
    def getresponse(self):
        return self.response
    def close(self):
        self.closed = True

class TransportTests(unittest.TestCase):
    def run_fixture(self, response, fail=False, clock=lambda: 0):
        conn = Connection(response, fail)
        def factory(host, **kwargs):
            self.assertEqual(host, HOST)
            self.assertEqual(kwargs['port'], 443)
            self.assertEqual(kwargs['timeout'], 60)
            self.assertEqual(kwargs['context'].verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(kwargs['context'].check_hostname)
            return conn
        result = submit_once('test','hello',SECRET,connection_factory=factory,clock=clock)
        self.assertEqual(len(conn.requests), 1)
        self.assertTrue(conn.closed)
        args, kwargs = conn.requests[0]
        self.assertEqual(args, ('POST', PATH))
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer '+SECRET)
        self.assertNotIn(SECRET, str(result))
        return result
    def test_success(self):
        self.assertEqual(self.run_fixture(Response())['status'], 'complete')
    def test_redirect_not_followed(self):
        self.assertEqual(self.run_fixture(Response(status=307))['reason'], 'http_status')
    def test_timeout_no_retry(self):
        self.assertEqual(self.run_fixture(Response(),True)['reason'], 'transport_uncertain')
    def test_body_limit(self):
        self.assertEqual(self.run_fixture(Response(b'x'*65537))['reason'], 'response_size')
    def test_unexpected_encoding(self):
        self.assertEqual(self.run_fixture(Response(headers={'Content-Encoding':'gzip'}))['reason'], 'response_encoding')
    def test_wrong_content_type(self):
        self.assertEqual(self.run_fixture(Response(headers={'Content-Type':'text/html'}))['reason'], 'response_type')
    def test_deadline(self):
        ticks = iter([0,91])
        self.assertEqual(self.run_fixture(Response(),clock=lambda:next(ticks))['reason'], 'deadline')
    def test_invalid_credential_never_connects(self):
        with self.assertRaises(ValueError):
            submit_once('test','hello','bad',connection_factory=lambda *a,**k:self.fail('connected'))
    def test_rejected_response(self):
        body=json.dumps({'id':'test','status':'unverified_response','reason':'output_limit','retry':False}).encode()
        self.assertEqual(self.run_fixture(Response(body,502))['reason'],'output_limit')

if __name__ == '__main__':
    unittest.main()
