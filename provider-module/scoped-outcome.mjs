// Store the bounded public/synthetic result before returning it to the broker.
// No receipt read endpoint, claim reset, allowance release or cost settlement.
// An absent receipt means unresolved, never zero usage or safe to retry.
export const OUTCOME_SQL = `UPDATE provider_task_approval SET outcome_json=?
 WHERE slot=1 AND state='claimed' AND task_id=? AND outcome_json IS NULL`;
export async function recordOutcome(env, task, body) {
  if (body.id !== task.id) return false;
  const encoded=JSON.stringify(body);
  if (new TextEncoder().encode(encoded).length>65536) return false;
  const result=await env.DB.prepare(OUTCOME_SQL).bind(encoded,task.id).run();
  return result?.meta?.changes===1;
}
