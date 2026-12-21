// Step debugger for a submitted batch job. DOM-free and clockless: the view calls step/run and paints
// the returned snapshot. The compiled program and its source cards are kept so the highlighted card
// is the FORTRAN card the interpreter is about to execute.
import { prepareJob } from './batch.js';
import { createExecution } from './fortran.js';

export function createDebugger(text, options = {}) {
  const job = prepareJob(text, options);
  const started = job.start();
  let exec = started.exec ?? null;
  let failure = started.result ?? null;
  let result = null;

  function variables() {
    if (!exec) return result?.variables ?? {};
    return exec.state().variables ?? {};
  }

  function snapshot() {
    const state = exec?.state();
    const status = failure ? 'error' : result?.status ?? state?.status ?? 'idle';
    return {
      status,
      steps: state?.steps ?? 0,
      currentCard: failure ? 0 : (result ? 0 : state?.currentCard ?? 0),
      returnCode: failure?.returnCode ?? result?.returnCode ?? 0,
      returnCodeText: `RC=${String(failure?.returnCode ?? result?.returnCode ?? 0).padStart(4, '0')}`,
      variables: variables(),
      lines: state?.lines ?? result?.lines ?? [],
      pages: result?.pages ?? [],
      result,
      failure,
      done: Boolean(failure || result),
      sourceCards: job.split.program.slice(),
    };
  }

  function finish() {
    // A compile failure (or an already-finished job) has no live execution to
    // run. Return the existing snapshot instead of throwing on a null exec.
    if (failure || result || !exec) return snapshot();
    result = job.finish(exec.run());
    return snapshot();
  }

  return {
    step() {
      if (failure || result || !exec) return snapshot();
      const state = exec.step();
      if (state.status !== 'running') result = job.finish(state);
      return snapshot();
    },
    run: finish,
    state: snapshot,
  };
}
