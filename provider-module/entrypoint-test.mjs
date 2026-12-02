import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './worker.mjs';
test('historical entrypoint denies even authenticated enabled requests',async()=>{
 let calls=0;
 const secret='a'.repeat(64);
 const env={TASK_SECRET:secret,TASK_ENABLED:'true',PLAN_VERIFIED:'free',AI:{run:async()=>{calls++;}}};
 const request=new Request('https://example.invalid/v1/task',{method:'POST',headers:{authorization:`Bearer ${secret}`,'content-type':'application/json'},body:JSON.stringify({id:'t1',prompt:'test'})});
 const response=await worker.fetch(request,env);
 assert.equal(response.status,503);
 assert.equal((await response.json()).error,'scoped_entrypoint_required');
 assert.equal(calls,0);
});

test('scoped task endpoint rejects overlapping credential audiences before admission', async () => {
  const {default: scopedWorker} = await import('./scoped-worker.mjs');
  const secret = 'b'.repeat(64);
  const env = {
    TASK_SECRET: secret,
    RECEIPT_SECRET: secret,
    TASK_ENABLED: 'true',
    PLAN_VERIFIED: 'free',
    get DB() { assert.fail('must reject before accessing D1'); },
    AI: {run: () => assert.fail('must reject before inference')}
  };
  const request = new Request('https://example.invalid/v1/task', {
    method: 'POST',
    headers: {authorization: 'Bearer ' + secret, 'content-type': 'application/json'},
    body: JSON.stringify({id: 't1', prompt: 'test'})
  });
  const response = await scopedWorker.fetch(request, env);
  assert.equal(response.status, 401);
  assert.equal((await response.json()).error, 'unauthorized');
});
