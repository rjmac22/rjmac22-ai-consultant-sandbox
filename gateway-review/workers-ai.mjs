// One explicitly approved synthetic inference. No public route, arbitrary model,
// prompt, tools, new credentials, retries, paid fallback or release authority.
export const MODEL = '@cf/openai/gpt-oss-120b';
export const COMMAND = 'ai pilot arithmetic';
const PROMPT = 'What is 17 + 25? Return only the integer, no explanation.';
const changes = result => result?.meta?.changes;
const configured = (env, now) => env.GATEWAY_ENABLED === 'true'
  && env.WORKERS_AI_ENABLED === 'true'
  && env.WORKERS_AI_PLAN_VERIFIED === 'free'
  && /^Ev[A-Za-z0-9]{1,100}$/.test(env.WORKERS_AI_APPROVED_EVENT || '')
  && /^\d{10}$/.test(env.WORKERS_AI_APPROVAL_EXPIRES || '')
  && Number(env.WORKERS_AI_APPROVAL_EXPIRES) > now
  && Number(env.WORKERS_AI_APPROVAL_EXPIRES) <= now + 900
  && !!env.SLACK_CHANNEL_ID && !!env.SLACK_BOT_TOKEN
  && typeof env.AI?.run === 'function';

const REPLY = 'Workers AI pilot: arithmetic fixture PASS (42). Model response verified for this fixture only.';
const active = async (env, clock) => {
  if (!configured(env, clock())) return false;
  const result = await env.DB.prepare(
    "SELECT enabled FROM workers_ai_control WHERE slot=1"
  ).all();
  return result.results.length === 1 && result.results[0].enabled === 1
    && configured(env, clock());
};

function answerOf(result) {
  if (!result || result.error || result.success === false || result.errors?.length) return null;
  if (result.finish_reason != null && result.finish_reason !== 'stop') return null;
  if (result.choices != null) {
    if (!Array.isArray(result.choices) || result.choices.length !== 1 ||
        result.choices[0]?.finish_reason !== 'stop' ||
        result.choices[0]?.message?.tool_calls?.length) return null;
    if (result.response != null && result.response !== result.choices[0]?.message?.content) return null;
  }
  // Accept only recognized textual envelopes and the exact fixture answer.
  const answer = result?.response ?? result?.choices?.[0]?.message?.content;
  return typeof answer === 'string' && answer.trim() === '42' ? '42' : null;
}

export async function runWorkersAI(env, send, clock) {
  if (!await active(env, clock)) return 'disabled';
  const id = env.WORKERS_AI_APPROVED_EVENT;
  const item = (await env.DB.prepare(
    "SELECT event_id,channel,thread_ts FROM command_inbox WHERE event_id=? AND command=? AND channel=? AND receipt_state='sent'"
  ).bind(id,COMMAND,env.SLACK_CHANNEL_ID).all()).results[0];
  if (!item || !/^\d{10}\.\d{6}$/.test(item.thread_ts)) return 'pending';
  // A singleton durable record imposes one lifetime attempt for this pilot.
  // A crash after claim is intentionally not retried.
  if (!await active(env, clock)) return 'disabled';
  const claim = await env.DB.prepare(
    "INSERT OR IGNORE INTO workers_ai_pilot(slot,event_id,state,updated_at) SELECT 1,?,'claimed',? WHERE EXISTS (SELECT 1 FROM workers_ai_control WHERE slot=1 AND enabled=1)"
  ).bind(id,clock()).run();
  if (changes(claim) !== 1) return 'already-attempted';
  const transition = async (from,to) => changes(await env.DB.prepare(
    "UPDATE workers_ai_pilot SET state=?,updated_at=? WHERE slot=1 AND event_id=? AND state=? AND (? != 'publishing' OR EXISTS (SELECT 1 FROM workers_ai_control WHERE slot=1 AND enabled=1))"
  ).bind(to,clock(),id,from,to).run()) === 1;
  if (!await active(env, clock)) {
    await transition('claimed','blocked'); return 'blocked';
  }
  let result;
  let timer;
  try {
    // Local deadline does not imply provider cancellation; no automatic retry.
    result = await Promise.race([
      env.AI.run(MODEL,{messages:[{role:'user',content:PROMPT}],max_tokens:256,stream:false}),
      new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('deadline')),20000);})
    ]);
    if (answerOf(result) !== '42') throw Error('unexpected response');
  } catch {
    await transition('claimed','uncertain'); return 'uncertain';
  } finally { clearTimeout(timer); }
  if (!await transition('claimed','ready')) return 'uncertain';
  if (!await active(env, clock)) return 'ready';
  if (!await transition('ready','publishing')) return 'uncertain';
  if (!await active(env, clock)) {
    await transition('publishing','blocked'); return 'blocked';
  }
  try {
    const response = await send('https://slack.com/api/chat.postMessage',{
      method:'POST',redirect:'error',signal:AbortSignal.timeout(8000),
      headers:{authorization:`Bearer ${env.SLACK_BOT_TOKEN}`,'content-type':'application/json'},
      body:JSON.stringify({channel:item.channel,thread_ts:item.thread_ts,
        text:REPLY,
        unfurl_links:false,unfurl_media:false})
    });
    const body = await response.json();
    if (!response.ok || body.ok !== true || body.channel !== item.channel ||
        !/^\d{10}\.\d{6}$/.test(body.ts || '') || body.message?.ts !== body.ts ||
        body.message?.thread_ts !== item.thread_ts || body.message?.text !== REPLY) throw Error('unverified reply');
    const final = await env.DB.prepare(
      "UPDATE workers_ai_pilot SET state='posted',reply_ts=?,updated_at=? WHERE slot=1 AND event_id=? AND state='publishing'"
    ).bind(body.ts,clock(),id).run();
    return changes(final) === 1 ? 'posted' : 'uncertain';
  } catch {
    await transition('publishing','uncertain'); return 'uncertain';
  }
}
