const MODEL = '@cf/openai/gpt-oss-120b';
const MAX_BYTES = 4096;
const json = (body, status=200) => Response.json(body, {status, headers:{'cache-control':'no-store'}});

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path !== '/v1/task' || request.method !== 'POST') return json({error:'not_found'},404);
    if (!/^[a-f0-9]{64}$/.test(env.TASK_SECRET || '') ||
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
        typeof task.id!=='string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(task.id) ||
        typeof task.prompt!=='string' || !task.prompt.trim() || task.prompt.length>2000)
      return json({error:'invalid_task'},400);
    if (typeof env.AI?.run!=='function') return json({error:'binding_missing'},503);
    // Manual synthetic/public-data pilot. No tools, writes, fallback or automatic retry.
    try {
      const result=await env.AI.run(MODEL,{messages:[{role:'user',content:task.prompt}],max_tokens:512,stream:false});
      const choice=result?.choices?.[0];
      if(result?.model!==MODEL || result?.error || result?.errors?.length || result?.success===false || result?.choices?.length!==1 ||
         choice?.finish_reason!=='stop' || choice?.message?.tool_calls?.length || choice?.message?.function_call || choice?.message?.refusal ||
         typeof choice?.message?.content!=='string' || choice.message.content.length>8192)
        return json({id:task.id,status:'unverified_response',retry:false},502);
      const u=result.usage || {};
      return json({id:task.id,status:'complete',model:MODEL,answer:choice.message.content,usage:{prompt_tokens:u.prompt_tokens,completion_tokens:u.completion_tokens,neurons:u.neurons}});
    } catch { return json({id:task.id,status:'unknown',retry:false},502); }
  }
};
