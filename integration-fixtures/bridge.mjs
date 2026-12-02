// Disposable offline test bridge only. No network or provider binding.
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {pathToFileURL} from 'node:url';
const [database, modulePath] = process.argv.slice(2);
const worker = (await import(pathToFileURL(modulePath))).default;
const input=JSON.parse(readFileSync(0,'utf8'));
const db=new DatabaseSync(database);
try {
 const env={TASK_SECRET:'a'.repeat(64),RECEIPT_SECRET:'b'.repeat(64),TASK_ENABLED:'true',RECEIPT_ENABLED:'true',PLAN_VERIFIED:'free',
 DB:{prepare:sql=>({bind:(...args)=>({run:async()=>({meta:{changes:Number(db.prepare(sql).run(...args).changes)}}),all:async()=>({results:db.prepare(sql).all(...args)})})})},
 AI:{run:async(model,options)=>{
  db.prepare('INSERT INTO fixture_invocations(prompt) VALUES (?)').run(options.messages[0].content);
  if(input.fail) throw Error('synthetic provider failure');
  return {model,choices:[{finish_reason:'stop',message:{content:'Synthetic answer: '+options.messages[0].content}}],usage:{prompt_tokens:4,completion_tokens:6,neurons:1.5}};
 }}};
 const response=await worker.fetch(new Request('https://example.invalid'+input.path,{method:input.method,headers:input.headers,body:input.body??undefined}),env);
 const raw=Buffer.from(await response.arrayBuffer());
 process.stdout.write(JSON.stringify({status:response.status,headers:[...response.headers],body:raw.toString('base64')}));
} finally {db.close()}
