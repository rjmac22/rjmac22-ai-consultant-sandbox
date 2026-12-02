import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {runWorkersAI, MODEL, COMMAND} from './workers-ai.mjs';

const NOW=1796227200;
function fixture(){
  const sql=new DatabaseSync(':memory:');
  sql.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
  sql.prepare("INSERT INTO command_inbox(event_id,channel,thread_ts,command,received_at,updated_at,receipt_state) VALUES (?,?,?,?,?,?,'sent')").run('EvOne','C_TEST','1796227200.000001',COMMAND,NOW,NOW);
  const DB={prepare(q){const query=(...args)=>({async run(){return {meta:{changes:Number(sql.prepare(q).run(...args).changes)}}},async all(){return {results:sql.prepare(q).all(...args)}}});return {...query(),bind:query};}};
  let calls=0,posts=0;
  const env={DB,GATEWAY_ENABLED:'true',WORKERS_AI_ENABLED:'true',WORKERS_AI_PLAN_VERIFIED:'free',WORKERS_AI_APPROVED_EVENT:'EvOne',WORKERS_AI_APPROVAL_EXPIRES:String(NOW+300),SLACK_CHANNEL_ID:'C_TEST',SLACK_BOT_TOKEN:'synthetic',AI:{async run(model,options){calls++;assert.equal(model,MODEL);assert.equal(options.max_tokens,256);assert.equal(options.stream,false);assert.equal(options.messages.length,1);assert.match(options.messages[0].content,/17 \+ 25/);assert.equal(options.tools,undefined);return {response:'42'};}}};
  const send=async(url,opts)=>{posts++;assert.equal(url,'https://slack.com/api/chat.postMessage');const body=JSON.parse(opts.body);assert.equal(body.channel,'C_TEST');assert.equal(body.thread_ts,'1796227200.000001');return Response.json({ok:true,channel:'C_TEST',ts:'1796227200.000002'});};
  return {sql,env,send,calls:()=>calls,posts:()=>posts,state:()=>sql.prepare('SELECT state FROM workers_ai_pilot').get()?.state,run:()=>runWorkersAI(env,send,()=>NOW)};
}
test('single successful provider call and reply; no repeated effects',async()=>{const f=fixture();assert.equal(await f.run(),'posted');assert.equal(await f.run(),'already-attempted');assert.equal(f.calls(),1);assert.equal(f.posts(),1);assert.equal(f.state(),'posted');});
test('concurrent duplicate claims',async()=>{const f=fixture();await Promise.all([f.run(),f.run(),f.run()]);assert.equal(f.calls(),1);assert.equal(f.posts(),1);});
test('disabled, paid or stale approval',async()=>{for(const patch of [{WORKERS_AI_ENABLED:'false'},{WORKERS_AI_PLAN_VERIFIED:'paid'},{WORKERS_AI_APPROVAL_EXPIRES:String(NOW)},{WORKERS_AI_APPROVAL_EXPIRES:String(NOW+901)},{GATEWAY_ENABLED:'false'},{AI:undefined}]){const f=fixture();Object.assign(f.env,patch);assert.equal(await f.run(),'disabled');assert.equal(f.state(),undefined);assert.equal(f.calls(),0);}});
test('wrong event, channel, command or unsent receipt',async()=>{for(const patch of [{WORKERS_AI_APPROVED_EVENT:'EvOther'},{SLACK_CHANNEL_ID:'C_OTHER'}]){const f=fixture();Object.assign(f.env,patch);assert.equal(await f.run(),'pending');assert.equal(f.calls(),0);}for(const update of ["UPDATE command_inbox SET command='arbitrary prompt'","UPDATE command_inbox SET receipt_state='pending'"]){const f=fixture();f.sql.exec(update);assert.equal(await f.run(),'pending');assert.equal(f.calls(),0);}});
test('provider error or wrong answer quarantined',async()=>{for(const run of [async()=>{throw Error('quota')},async()=>({response:'43'}),async()=>({response:'42\n@everyone'})]){const f=fixture();f.env.AI.run=run;assert.equal(await f.run(),'uncertain');assert.equal(await f.run(),'already-attempted');assert.equal(f.posts(),0);}});
test('crash after durable claim is not retried',async()=>{const f=fixture();f.sql.prepare("INSERT INTO workers_ai_pilot(slot,event_id,state,updated_at) VALUES(1,?,'claimed',?)").run('EvOne',NOW);assert.equal(await f.run(),'already-attempted');assert.equal(f.calls(),0);});
test('kill switch during inference prevents reply',async()=>{const f=fixture();f.env.AI.run=async()=>{f.env.WORKERS_AI_ENABLED='false';return {response:'42'};};assert.equal(await f.run(),'ready');assert.equal(f.posts(),0);});
test('ambiguous Slack reply is not resent',async()=>{const f=fixture();assert.equal(await runWorkersAI(f.env,async()=>{throw Error('network')},()=>NOW),'uncertain');assert.equal(await f.run(),'already-attempted');assert.equal(f.calls(),1);assert.equal(f.posts(),0);});
test('unexpected reply channel is quarantined',async()=>{const f=fixture();assert.equal(await runWorkersAI(f.env,async()=>Response.json({ok:true,channel:'OTHER',ts:'1796227200.000002'}),()=>NOW),'uncertain');assert.equal(await f.run(),'already-attempted');});
