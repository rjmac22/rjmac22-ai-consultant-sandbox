// Candidate entrypoint, not deployed. Existing auth/parser/model adapter with
// mandatory durable approval. The legacy manual entrypoint remains disabled.
import {makeWorker} from './worker.mjs';
import {claimApprovedTask} from './scoped-admission.mjs';
import {recordOutcome} from './scoped-outcome.mjs';
export default makeWorker(claimApprovedTask, recordOutcome);
