import test from 'node:test';
import assert from 'node:assert/strict';
import {makeWorker} from './worker.mjs';
// Parser and model unit tests only, never a deployable entrypoint.
const worker=makeWorker(async()=>true);
const secret='a'.repeat(64), model='@cf/openai/gpt-oss-120b';
const answer=(content='ok',finish_reason='stop')=>({model,choices:[{finish_reason,message:{content}}]});
function fixture(result=answer()){let n=0;const env={TASK_SECRET:secret,TASK_ENABLED:'true',PLAN_VERIFIED:'free',AI:{run:async()=>{n++;return result}}};return {env,calls:()=>n};}
const req=(body=JSON.stringify({id:'t1',prompt:'test'}))=>new Request('https://example.invalid/v1/task',{method:'POST',headers:{authorization:`Bearer ${secret}`,'content-type':'application/json'},body});
for(const [reason,result] of [['provider_error',{error:'x'}],['model_mismatch',{model:'wrong'}],['unexpected_choices',{model,choices:[]}],['output_limit',answer('partial','length')],['unexpected_finish',answer('x','other')],['non_answer',{model,choices:[{finish_reason:'stop',message:{content:'x',tool_calls:[{}]}}]}],['empty_answer',answer(' ')],['answer_too_large',answer('x'.repeat(8193))]])test(reason,async()=>{const f=fixture(result);const r=await worker.fetch(req(),f.env);assert.equal(r.status,502);assert.equal((await r.json()).reason,reason);assert.equal(f.calls(),1);});
test('malformed JSON and UTF8',async()=>{for(const body of ['{',new Uint8Array([0xff])]){const f=fixture();assert.equal((await worker.fetch(req(body),f.env)).status,400);assert.equal(f.calls(),0);}});
test('exact byte limit and over',async()=>{const f=fixture();const base=JSON.stringify({id:'t1',prompt:'test'});const body=base.padEnd(4096,' ');assert.equal((await worker.fetch(req(body),f.env)).status,200);assert.equal((await worker.fetch(req(body+' '),f.env)).status,413);assert.equal(f.calls(),1);});
test('trailing newlines in secret and ID',async()=>{const f=fixture();f.env.TASK_SECRET+='\n';assert.equal((await worker.fetch(req(),f.env)).status,401);f.env.TASK_SECRET=secret;assert.equal((await worker.fetch(req(JSON.stringify({id:'x\n',prompt:'x'})),f.env)).status,400);assert.equal(f.calls(),0);});
test('invalid usage excluded',async()=>{const f=fixture({...answer(),usage:{prompt_tokens:-1,completion_tokens:Infinity,neurons:'1'}});const r=await worker.fetch(req(),f.env);assert.deepEqual((await r.json()).usage,{});});
test('provider exception no retry and missing binding',async()=>{const f=fixture();let n=0;f.env.AI.run=async()=>{n++;throw Error('x')};const r=await worker.fetch(req(),f.env);assert.equal(r.status,502);assert.deepEqual(await r.json(),{id:'t1',status:'unknown',retry:false});assert.equal(n,1);delete f.env.AI;assert.equal((await worker.fetch(req(),f.env)).status,503);});
