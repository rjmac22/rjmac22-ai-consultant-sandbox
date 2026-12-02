// Candidate entrypoint, not deployed. Existing auth/parser/model adapter with
// mandatory durable approval. The legacy manual entrypoint remains disabled.
import {makeWorker} from './worker.mjs';
import {claimApprovedTask} from './scoped-admission.mjs';
import {recordOutcome} from './scoped-outcome.mjs';
import {recoverOutcome} from './scoped-recovery.mjs';
const inference=makeWorker(claimApprovedTask, recordOutcome);
export default {async fetch(request,env){
 if(new URL(request.url).pathname.startsWith('/v1/receipt/')) return recoverOutcome(request,env);
 return inference.fetch(request,env);
}};
