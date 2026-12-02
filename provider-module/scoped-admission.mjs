// Offline candidate: reuse the existing D1 singleton-claim pattern.
// Only trusted administration may provision the approval row. Never reset it
// after an attempt, including an uncertain response. No scheduler or secrets.
export const CLAIM_SQL = `UPDATE provider_task_approval SET state='claimed', claimed_at=?
 WHERE slot=1 AND state='approved' AND task_id=? AND prompt_sha256=?
 AND expires_at>? AND expires_at<=? AND enabled=1`;
export async function claimApprovedTask(env, task, clock=()=>Math.floor(Date.now()/1000)) {
  if (env.TASK_ENABLED !== 'true' || env.PLAN_VERIFIED !== 'free' || !env.DB) return false;
  const bytes=new TextEncoder().encode(task.prompt);
  // Reject unpaired surrogates instead of hashing their replacement character.
  if (new TextDecoder('utf-8',{ignoreBOM:true}).decode(bytes)!==task.prompt) return false;
  const digest=await crypto.subtle.digest('SHA-256',bytes);
  const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
  const now=clock();
  if (!Number.isSafeInteger(now) || now<0) return false;
  // A single atomic update: only the exact approved prompt and ID can claim.
  // A crash or ambiguous commit is not grounds for retrying inference.
  const result=await env.DB.prepare(CLAIM_SQL).bind(now,task.id,hash,now,now+900).run();
  return result?.meta?.changes===1;
}
