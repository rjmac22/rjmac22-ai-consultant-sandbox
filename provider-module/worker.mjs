const MODEL = '@cf/openai/gpt-oss-120b';
const MAX_BYTES = 4096;
const MAX_OUTPUT = 2048;
const json = (body, status=200) => Response.json(body, {status, headers:{'cache-control':'no-store'}});

export function makeWorker(admit, record = async()=>true) {
  if (typeof admit !== 'function') throw new TypeError('admission required');
  return {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path !== '/v1/task' || request.method !== 'POST') return json({error:'not_found'},404);
    if (!/^[a-f0-9]{64}(?![\s\S])/.test(env.TASK_SECRET || '') ||
        env.TASK_SECRET === env.RECEIPT_SECRET ||
        request.headers.get('authorization') !== `Bearer ${env.TASK_SECRET}`)
      return json({error:'unauthorized'},401);
    if (env.TASK_ENABLED !== 'true' || env.PLAN_VERIFIED !== 'free') return json({error:'disabled'},503);
    if (!/^application\/json(?:\s*;|$)/i.test(request.headers.get('content-type') || '')) return json({error:'content_type'},415);
    let task;
    const reader = request.body?.getReader();
    if (!reader) return json({error:'invalid_body'},400);
    try {
      const buffer = new Uint8Array(MAX_BYTES); let n=0;
      for (;;) {
        const {done,value}=await reader.read(); if(done) break;
        if (n+value.length>MAX_BYTES) { await reader.cancel(); return json({error:'too_large'},413); }
        buffer.set(value,n); n+=value.length;
      }
      task=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(buffer.subarray(0,n)));
    } catch { return json({error:'invalid_body'},400); }
    finally { reader.releaseLock(); }
    if (!task || typeof task !== 'object' || Array.isArray(task) || Object.keys(task).length!==2 ||
        typeof task.id!=='string' || !/^[a-zA-Z0-9_-]{1,64}(?![\s\S])/.test(task.id) ||
        typeof task.prompt!=='string' || !task.prompt.trim() || task.prompt.length>2000)
      return json({error:'invalid_task'},400);
    if (typeof env.AI?.run!=='function') return json({error:'binding_missing'},503);
    try {
      if (!await admit(env, task)) return json({error:'not_approved_or_already_attempted'},409);
    } catch { return json({error:'admission_uncertain'},503); }
    // No tools, fallback or automatic retry. Persist outcome before delivery.
    let body, status;
    try {
      const result=await env.AI.run(MODEL,{messages:[{role:'user',content:task.prompt}],max_tokens:MAX_OUTPUT,stream:false});
      const choice=result?.choices?.[0];
      const u=result?.usage || {};
      const usage=Object.fromEntries(['prompt_tokens','completion_tokens','neurons'].filter(k=>typeof u[k]==='number' && Number.isFinite(u[k]) && u[k]>=0).map(k=>[k,u[k]]));
      let reason;
      if(result?.error || result?.errors?.length || result?.success===false) reason='provider_error';
      else if(result?.model!==MODEL) reason='model_mismatch';
      else if(!Array.isArray(result?.choices) || result.choices.length!==1) reason='unexpected_choices';
      else if(choice?.finish_reason==='length') reason='output_limit';
      else if(choice?.finish_reason!=='stop') reason='unexpected_finish';
      else if(choice?.message?.tool_calls?.length || choice?.message?.function_call || choice?.message?.refusal) reason='non_answer';
      else if(typeof choice?.message?.content!=='string' || !choice.message.content.trim()) reason='empty_answer';
      else if(choice.message.content.length>8192) reason='answer_too_large';
      if(reason) { body={id:task.id,status:'unverified_response',reason,usage,retry:false}; status=502; }
      else { body={id:task.id,status:'complete',model:MODEL,answer:choice.message.content,usage}; status=200; }
    } catch { body={id:task.id,status:'unknown',retry:false}; status=502; }
    try {
      if (!await record(env,task,body)) throw Error('receipt not confirmed');
    } catch { return json({id:task.id,status:'unknown',retry:false},502); }
    return json(body,status);
  }
};
}

// No manual inference entrypoint in the candidate. Only scoped-worker.mjs
// can serve an approved task. Accidental deployment of this module denies all.
export default {async fetch(){return json({error:'scoped_entrypoint_required'},503);}};
