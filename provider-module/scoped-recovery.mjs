// Read-only receipt recovery. Separate revocable credential, exact ID and
// prompt digest. No AI binding, claim changes or quota release on this path.
const json=(body,status)=>Response.json(body,{status,headers:{'cache-control':'no-store'}});
const hex=s=>typeof s==='string' && /^[a-f0-9]{64}(?![\s\S])/.test(s);
export async function recoverOutcome(request,env){
 const url=new URL(request.url);
 const match=/^\/v1\/receipt\/([A-Za-z0-9_-]{1,64})$/.exec(url.pathname);
 if(request.method!=='GET'||!match||url.search) return json({error:'not_found'},404);
 if(!hex(env.RECEIPT_SECRET)||env.RECEIPT_SECRET===env.TASK_SECRET||request.headers.get('authorization')!==`Bearer ${env.RECEIPT_SECRET}`) return json({error:'unauthorized'},401);
 if(env.RECEIPT_ENABLED!=='true'||!env.DB) return json({error:'disabled'},503);
 const digest=request.headers.get('x-task-sha256');
 if(!hex(digest)) return json({error:'invalid_digest'},400);
 try{
  const result=await env.DB.prepare("SELECT outcome_json FROM provider_task_approval WHERE slot=1 AND state='claimed' AND task_id=? AND prompt_sha256=?").bind(match[1],digest).all();
  if(!Array.isArray(result.results)||result.results.length!==1) return json({error:'not_found'},404);
  const raw=result.results[0].outcome_json;
  if(raw===null) return json({error:'unresolved'},409);
  if(typeof raw!=='string'||new TextEncoder().encode(raw).length>65536) throw Error('invalid stored receipt');
  const body=JSON.parse(raw);
  if(body?.id!==match[1]||!['complete','unknown','unverified_response'].includes(body.status)) throw Error('invalid stored receipt');
  // The broker still validates the original wire result contract. Recovery
  // remains available after the inference approval expires, until revoked.
  return new Response(raw,{status:body.status==='complete'?200:502,headers:{'content-type':'application/json','cache-control':'no-store'}});
 }catch{return json({error:'recovery_uncertain'},503);}
}
