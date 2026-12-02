"""Exercise exact JS admission/receipt code against the Python durable queue.
Subprocess bridge reconstructs HTTP framing; no live TLS, D1, model or service.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import unittest
from offline_reliability import FaultInjector, StateStoreError
from tests.support import Harness
from scoped_credential import load_scoped_credential, load_receipt_credential
from transport import submit_once, recover_once
from startup_recovery import resume_existing
from test_framing import Connection


class CrossRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.provider = Path(os.environ['PROVIDER_FIXTURE_DIR']).resolve()
        self.db = self.root/'provider.sqlite3'
        self.prompt = 'Check the synthetic reconciliation Δ 🌍'
        self.digest = hashlib.sha256(self.prompt.encode()).hexdigest()
        for name, value in [('workers-ai-task','a'*64),('workers-ai-receipt','b'*64)]:
            path = self.root/name
            path.write_text(value)
            path.chmod(0o400)
        now = int(time.time())
        day = now//86400
        with sqlite3.connect(self.db) as db:
            db.executescript((self.provider/'scoped-approval.sql').read_text())
            db.execute('CREATE TABLE fixture_invocations(prompt TEXT NOT NULL)')
            db.execute("INSERT INTO provider_task_approval(slot,task_id,prompt_sha256,expires_at,enabled,state,quota_day,observed_at,used_milli,reserved_milli,evidence_sha256) VALUES(1,?,?,?,1,'approved',?,?,?,?,?)", ('t1',self.digest,min(now+300,(day+1)*86400),day,now,50000,9950000,'c'*64))
        self.methods = []
        self.fail = False
        self.fault = FaultInjector(seed=4)
        self.h = Harness(self.tmp.name, crash_policy='fail', handler=self.handler,
                         fault_injector=self.fault, lease_seconds=120)
        self.addCleanup(self.h.close)
        self.fault.clock = self.h.clock
        self.h.add_task('t1', {'prompt':self.prompt}, max_attempts=1)
        self.a = self.h.client.fetch().assignment

    def factory(self, *args, **kwargs):
        outer = self
        class Bridge(Connection):
            def request(self, method, path, body=None, headers=None):
                outer.methods.append(method)
                p = subprocess.run(['node',str(Path(__file__).with_name('bridge.mjs')),str(outer.db),str(outer.provider/'scoped-worker.mjs')], input=json.dumps(dict(method=method,path=path,body=body.decode() if body else None,headers=headers,fail=outer.fail)), text=True,capture_output=True,check=True,timeout=10)
                response = json.loads(p.stdout)
                raw = base64.b64decode(response['body'],validate=True)
                head = ''.join(f'{k}: {v}\r\n' for k,v in response['headers'])
                self.wire = (f'HTTP/1.1 {response["status"]} Fixture\r\n'+head+f'Content-Length: {len(raw)}\r\n\r\n').encode()+raw
                super().request(method,path)
        return Bridge(b'')

    def handler(self, assignment):
        return submit_once(assignment.task_id,assignment.payload['prompt'],load_scoped_credential(str(self.root)),connection_factory=self.factory)

    def interrupt(self):
        self.fault.fail_next('store.enqueue_outbox',StateStoreError('synthetic local commit loss'))
        self.assertEqual(self.h.client.process(self.a).status,'store_error')
        self.fault.reset()
        self.h.reopen(crash_policy='fail',auto_recover=False)

    def resume(self):
        return resume_existing(self.h.client,reservation=dict(assignment_id=self.a.assignment_id,task_id='t1',worker_id=self.h.worker_id,prompt_sha256=self.digest),receipt_secret=load_receipt_credential(str(self.root)),clock=self.h.clock.now,connection_factory=self.factory)

    def check_provider(self):
        with sqlite3.connect(self.db) as db:
            calls = db.execute('SELECT prompt FROM fixture_invocations').fetchall()
            self.assertEqual(calls,[(self.prompt,)])
            return db.execute('SELECT state,reserved_milli,outcome_json FROM provider_task_approval').fetchone()

    def test_complete_delivery(self):
        self.assertEqual(self.h.client.process(self.a).status,'completed')
        self.assertEqual(self.h.coordinator.task('t1').state,'completed')
        state, reservation, raw = self.check_provider()
        self.assertEqual((state,reservation),('claimed',9950000))
        self.assertEqual(json.loads(raw)['answer'],'Synthetic answer: '+self.prompt)
        self.assertEqual(self.methods,['POST'])

    def test_restart_after_commit_failure(self):
        self.interrupt()
        self.assertEqual(self.resume(),'acknowledged')
        self.assertEqual(self.h.coordinator.task('t1').state,'completed')
        self.assertEqual(self.h.store.list_outbox()[0]['state'],'DONE')
        self.assertEqual(self.methods,['POST','GET'])
        self.check_provider()
        self.assertEqual(self.resume(),'held')
        # Explicit synthetic duplicate probe, not a broker retry.
        self.assertEqual(self.handler(self.a)['status'],'unknown')
        self.check_provider()

    def test_unknown_stays_held(self):
        self.fail=True
        self.interrupt()
        self.assertEqual(self.resume(),'held')
        self.assertEqual(self.h.store.get_assignment(self.a.assignment_id)['state'],'EXECUTING')
        self.assertEqual(self.h.store.list_outbox(),[])
        state, reservation, raw = self.check_provider()
        self.assertEqual((state,reservation),('claimed',9950000))
        self.assertEqual(json.loads(raw)['status'],'unknown')
        self.assertEqual(self.methods,['POST','GET'])
