import json
import unittest
from client import MODEL, encode_task, decode_result

class WireTests(unittest.TestCase):
    def setUp(self):
        self.good = {'id':'t1','status':'complete','model':MODEL,'answer':'Useful answer',
                     'usage':{'prompt_tokens':89,'completion_tokens':480,'neurons':35.56}}
    def decode(self, obj=None, code=200):
        return decode_result('t1', code, json.dumps(self.good if obj is None else obj).encode())
    def test_encoding(self):
        self.assertEqual(json.loads(encode_task('t1','hello')), {'id':'t1','prompt':'hello'})
    def test_invalid_requests(self):
        for tid, prompt in [('x\n','x'),('x',' '),('x','x'*2001),('x','😀'*1001),('x','界'*2000),('x','\ud800')]:
            with self.subTest(tid=tid,prompt=prompt[:8]), self.assertRaises(ValueError):
                encode_task(tid,prompt)
    def test_complete(self):
        result=self.decode()
        self.assertEqual(result, {**self.good,'retry':False})
    def test_correlation(self):
        self.assertEqual(self.decode({**self.good,'id':'wrong'})['reason'],'correlation')
    def test_invalid_success(self):
        for change in [{'model':'wrong'},{'answer':' '},{'answer':'x'*8193},{'reasoning':'not wanted'}, {'usage':{}},{'usage':{'prompt_tokens':True,'completion_tokens':1,'neurons':1}}, {'usage':{'prompt_tokens':1,'completion_tokens':1,'neurons':float('nan')}}]:
            with self.subTest(change=list(change)):
                self.assertEqual(self.decode({**self.good,**change})['status'],'unknown')
    def test_rejected_result(self):
        r=self.decode({'id':'t1','status':'unverified_response','reason':'output_limit','retry':False,'usage':self.good['usage']},502)
        self.assertEqual(r, {'id':'t1','status':'unknown','reason':'output_limit','retry':False,'usage':self.good['usage']})
    def test_malformed(self):
        for raw in [b'\xff', b'{', b'[]', b'{"id":"t1","id":"t2"}', b'x'*65537]:
            with self.subTest(raw=raw[:20]):
                self.assertEqual(decode_result('t1',200,raw)['status'],'unknown')
    def test_wrong_status_no_retry(self):
        for code in [401,403,429,500,502,503]:
            self.assertFalse(self.decode(code=code)['retry'])
            self.assertEqual(self.decode(code=code)['status'],'unknown')
    def test_missing_usage_on_failure(self):
        r=self.decode({'id':'t1','status':'unverified_response','reason':'empty_answer','retry':False},502)
        self.assertNotIn('usage',r)
        self.assertEqual(r['status'],'unknown')
    def test_untrusted_reason(self):
        r=self.decode({'id':'t1','status':'unverified_response','reason':'secret detail','retry':False},502)
        self.assertEqual(r['reason'],'unconfirmed')

if __name__ == '__main__':
    unittest.main()
