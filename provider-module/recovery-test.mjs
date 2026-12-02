import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import worker from './scoped-worker.mjs';
const secret='b'.repeat(64), digest='c'.repeat(64);
const stored={id:'t1',status:'complete',model:'@cf/openai/gpt-oss-120b',answer:'synthetic',usage:{prompt_tokens:1,completion_tokens:1,neurons:1}};
function fixture(t,body=stored){
 const db=new DatabaseSync(':memory:');t.after(()=>db.close());
 db.exec(readFileSync(new URL('./scoped-approval.sql',import.meta.url),'utf8'));
 db.prepare("INSERT INTO provider_task_approval VALUES(1,?,?,1,0,'claimed',1,0,0,0,10000000,?,?)").run('t1',digest,digest,body===null?null:JSON.stringify(body));
 let calls=0;
 const env={TASK_SECRET:'a'.repeat(64),TASK_ENABLED:'false',RECEIPT_SECRET:secret,RECEIPT_ENABLED:'true',DB:{prepare:sql=>({bind:(...args)=>({all:async()=>({results:db.prepare(sql).all(...args)})})})},AI:{run:async()=>{calls++;throw Error('forbidden')}}};
 return {env,db,calls:()=>calls};
}
const req=(id='t1',hash=digest,token=secret,method='GET')=>new Request('https://example.invalid/v1/receipt/'+id,{method,headers:{authorization:`Bearer ${token}`,'x-task-sha256':hash}});
test('expired approval result recovered repeatedly without any state changes or inference',async t=>{const f=fixture(t);const before=f.db.prepare('SELECT * FROM provider_task_approval').get();for(let i=0;i<3;i++){const r=await worker.fetch(req(),f.env);assert.equal(r.status,200);assert.deepEqual(await r.json(),stored)}assert.deepEqual(f.db.prepare('SELECT * FROM provider_task_approval').get(),before);assert.equal(f.calls(),0)});
test('scope rejects wrong identity, digest, write credential and shared credential',async t=>{const f=fixture(t);for(const [request,status] of [[req('t2'),404],[req('t1','d'.repeat(64)),404],[req('t1',digest,f.env.TASK_SECRET),401],[req('t1','bad'),400],[req('t1',digest,secret,'POST'),404]])assert.equal((await worker.fetch(request,f.env)).status,status);f.env.TASK_SECRET=secret;assert.equal((await worker.fetch(req(),f.env)).status,401);assert.equal(f.calls(),0)});
test('unresolved remains unresolved; revoke read access independently',async t=>{const f=fixture(t,null);assert.equal((await worker.fetch(req(),f.env)).status,409);f.env.RECEIPT_ENABLED='false';assert.equal((await worker.fetch(req(),f.env)).status,503);assert.equal(f.calls(),0)});
test('unknown receipt recovered as unknown, corruption and read failure fail closed',async t=>{const body={id:'t1',status:'unknown',retry:false};const f=fixture(t,body);const r=await worker.fetch(req(),f.env);assert.equal(r.status,502);assert.deepEqual(await r.json(),body);f.db.prepare('UPDATE provider_task_approval SET outcome_json=?').run('{');assert.equal((await worker.fetch(req(),f.env)).status,503);f.env.DB={prepare:()=>{throw Error('read unavailable')}};assert.equal((await worker.fetch(req(),f.env)).status,503);assert.equal(f.calls(),0)});
