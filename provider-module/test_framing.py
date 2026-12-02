import http.client
import io
import json
import unittest
from client import MODEL
from transport import submit_once

GOOD = json.dumps({'id':'test','status':'complete','model':MODEL,'answer':'ok',
                   'usage':{'prompt_tokens':1,'completion_tokens':2,'neurons':3}}).encode()

class Socket:
    def __init__(self, wire):
        self.wire = wire
    def makefile(self, mode):
        return io.BytesIO(self.wire)

class Connection:
    def __init__(self, wire):
        self.wire = wire
        self.requests = 0
    def request(self, *args, **kwargs):
        self.requests += 1
    def getresponse(self):
        r = http.client.HTTPResponse(Socket(self.wire), method='POST')
        r.begin()
        return r
    def close(self):
        pass

class FramingTests(unittest.TestCase):
    def check(self, headers, body=GOOD):
        wire = b'HTTP/1.1 200 OK\r\n' + headers + b'\r\n\r\n' + body
        conn = Connection(wire)
        result = submit_once('test','hello','a'*64,connection_factory=lambda *a,**k:conn)
        self.assertEqual(conn.requests, 1)
        self.assertFalse(result['retry'])
        return result
    def test_fixed_length(self):
        self.assertEqual(self.check(b'Content-Type: application/json\r\nContent-Length: '+str(len(GOOD)).encode())['status'],'complete')
    def test_premature_eof_even_with_valid_json(self):
        self.assertEqual(self.check(b'Content-Type: application/json\r\nContent-Length: '+str(len(GOOD)+1).encode())['reason'],'response_framing')
    def test_duplicate_content_type(self):
        self.assertEqual(self.check(b'Content-Type: application/json; charset=utf-8\r\nContent-Type: text/html\r\nContent-Length: '+str(len(GOOD)).encode())['reason'],'response_type')
    def test_chunked(self):
        body = f'{len(GOOD):x}\r\n'.encode()+GOOD+b'\r\n0\r\n\r\n'
        self.assertEqual(self.check(b'Content-Type: application/json\r\nTransfer-Encoding: chunked',body)['status'],'complete')
    def test_chunked_missing_final_chunk(self):
        body = f'{len(GOOD):x}\r\n'.encode()+GOOD+b'\r\n'
        self.assertEqual(self.check(b'Content-Type: application/json\r\nTransfer-Encoding: chunked',body)['status'],'unknown')
    def test_ambiguous_framing(self):
        for h in (b'Content-Length: 2\r\nContent-Length: 3', b'Content-Length: 2\r\nTransfer-Encoding: chunked', b'Transfer-Encoding: gzip', b'Connection: close'):
            with self.subTest(h=h):
                self.assertEqual(self.check(b'Content-Type: application/json\r\n'+h)['reason'],'response_framing')
    def test_oversize_declared(self):
        self.assertEqual(self.check(b'Content-Type: application/json\r\nContent-Length: 65537')['reason'],'response_size')
    def test_conflicting_encoding(self):
        self.assertEqual(self.check(b'Content-Type: application/json\r\nContent-Encoding: identity\r\nContent-Encoding: gzip\r\nContent-Length: '+str(len(GOOD)).encode())['reason'],'response_encoding')

if __name__ == '__main__':
    unittest.main()
