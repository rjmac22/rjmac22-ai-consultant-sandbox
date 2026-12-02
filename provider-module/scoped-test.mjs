import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import worker from './scoped-worker.mjs';
const secret='a'.repeat(64), hash=s=>createHash('sha256').update(s).digest('hex');
const req=(id='t1',prompt='test')=>new Request('https://example.invalid/v1/task',{method:'POST',headers:{authorization:`Bearer ${secret}`,'content-type':'application/json'},body:JSON.stringify({id,prompt})});
function fixture(t,expiry=Math.floor(Date.now()/1000)+300,enabled=1){
 const now=Math.floor(Date.now()/1000), day=Math.floor(now/86400);
 const db=new DatabaseSync(':memory:'); t.after(()=>db.close());
 db.exec(readFileSync(new URL('./scoped-approval.sql',import.meta.url),'utf8'));
 db.prepare("INSERT INTO provider_task_approval VALUES(1,?,?,?,?,'approved',NULL,?,?,?,?,?)").run('t1',hash('test'),Math.min(expiry,(day+1)*86400),enabled,day,now,50000,9950000,hash('synthetic evidence'));
 let calls=0;
 const env={TASK_SECRET:secret,TASK_ENABLED:'true',PLAN_VERIFIED:'free',DB:{prepare:sql=>({bind:(...args)=>({run:async()=>({meta:{changes:Number(db.prepare(sql).run(...args).changes)}})})})},AI:{run:async()=>{calls++;return {model:'@cf/openai/gpt-oss-120b',choices:[{finish_reason:'stop',message:{content:'ok'}}]}}}};
 return {env,calls:()=>calls,db};
}
test('concurrent duplicate requests: one inference',async t=>{const f=fixture(t);const r=await Promise.all(Array.from({length:10},()=>worker.fetch(req(),f.env)));assert.equal(r.filter(x=>x.status===200).length,1);assert.equal(r.filter(x=>x.status===409).length,9);assert.equal(f.calls(),1)});
test('wrong task ID or changed prompt cannot consume approval',async t=>{const f=fixture(t);for(const r of [req('t2'),req('t1','altered')])assert.equal((await worker.fetch(r,f.env)).status,409);assert.equal(f.calls(),0);assert.equal((await worker.fetch(req(),f.env)).status,200)});
test('expiry and excessive approval window',async t=>{for(const expiry of [0,Math.floor(Date.now()/1000)+3600]){const f=fixture(t,expiry);f.db.prepare('UPDATE provider_task_approval SET expires_at=?').run(expiry);assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(f.calls(),0)}});
test('revoked approval',async t=>{const f=fixture(t,Math.floor(Date.now()/1000)+300,0);assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(f.calls(),0)});
test('provider failure does not reopen claim',async t=>{const f=fixture(t);let n=0;f.env.AI.run=async()=>{n++;throw Error('synthetic')};assert.equal((await worker.fetch(req(),f.env)).status,502);assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(n,1)});
test('missing or ambiguous admission fails closed',async t=>{const f=fixture(t);const original=f.env.DB;delete f.env.DB;assert.equal((await worker.fetch(req(),f.env)).status,409);f.env.DB={prepare:sql=>({bind:(...args)=>({run:async()=>{await original.prepare(sql).bind(...args).run();throw Error('lost claim acknowledgement')}})})};assert.equal((await worker.fetch(req(),f.env)).status,503);f.env.DB=original;assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(f.calls(),0)});
test('malformed Unicode cannot consume an approval',async t=>{const f=fixture(t);f.db.prepare('UPDATE provider_task_approval SET prompt_sha256=?').run(hash('\uFFFD'));assert.equal((await worker.fetch(req('t1','\uD800'),f.env)).status,409);assert.equal(f.calls(),0);assert.equal((await worker.fetch(req('t1','\uFFFD'),f.env)).status,200)});
test('stale, future and previous-day quota evidence reject before inference',async t=>{
 const now=Math.floor(Date.now()/1000);
 for(const [sql,value] of [['UPDATE provider_task_approval SET observed_at=?',now-301],['UPDATE provider_task_approval SET observed_at=?',now+60],['UPDATE provider_task_approval SET quota_day=?',Math.floor(now/86400)-1]]){
  const f=fixture(t);f.db.prepare(sql).run(value);assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(f.calls(),0);
 }
});
test('no allowance or invalid reservation cannot be provisioned',async t=>{
 const f=fixture(t);
 for(const [used,reserved] of [[10000000,0],[10000001,1],[-1,10000001],[50000,1],[50000.5,9949999.5]]){
  assert.throws(()=>f.db.prepare('UPDATE provider_task_approval SET used_milli=?,reserved_milli=?').run(used,reserved));
 }
 assert.equal(f.calls(),0);
});
test('approval cannot outlive quota day',async t=>{
 const f=fixture(t),day=Math.floor(Date.now()/1000/86400);
 f.db.prepare('UPDATE provider_task_approval SET expires_at=?').run((day+1)*86400+1);
 assert.equal((await worker.fetch(req(),f.env)).status,409);assert.equal(f.calls(),0);
});
test('unknown outcome keeps full reservation and claim',async t=>{
 const f=fixture(t);f.env.AI.run=async()=>{throw Error('synthetic provider failure')};
 assert.equal((await worker.fetch(req(),f.env)).status,502);
 const row=f.db.prepare('SELECT state,used_milli,reserved_milli FROM provider_task_approval').get();
 assert.equal(row.state,'claimed');assert.equal(row.used_milli,50000);assert.equal(row.reserved_milli,9950000);
 assert.equal((await worker.fetch(req(),f.env)).status,409);
});
