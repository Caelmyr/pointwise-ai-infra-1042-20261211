# Trial and bulletin protocol

The CLI runs `python3 -m recoverwatch --root <directory> call <operation> --data '<json>'`. Use `--file` when arguments are in a JSON file. The HTTP server lists operations at `/routes` and uses `/ops/<operation>`. POST accepts a JSON body. GET accepts the same arguments as URL-encoded JSON in `args`.

- `enroll` takes `run`, `build`, `depots`, `workers`, and `cutoff`. The cutoff is an absolute integer minute on the trial clock.
- `scope-set` binds a scope to registered depots, one purpose (`canary`, `replay`, or `commission`), an elapsed-minute `deadline`, a recovery `floor` as `[numerator, denominator]`, and an optional `minimum` with default 3. The scope can be changed until the trial freezes.
- `intake` takes `run`, `worker`, zero-based `page`, and `rows`. Each row needs a unique `trace`, a `depot`, `fault` and `stop` on the trial clock, and `outcome` (`restored` or `censored`). The relative elapsed time is `stop - fault`. Page arrival order is independent of page number.
- `worker-close` takes `run`, `worker`, and the total number of `pages`. It requires contiguous page numbers starting at zero. `freeze` seals a run once all workers are closed and verifies that trace identifiers are unique.
- `preview` takes `run` and `scope`. It retains a private table of relative minute, sample size, at-risk counts, observed recoveries, observation cutoffs, and recovery fractions. `latency-view` can return quantiles, exposure for `horizon`, and event counts split by `clock_bins`.
- `publish` takes `run` and a `scopes` array. A scope needs a preview and must satisfy its minimum observation count. `release-view` reads the public bulletin, including its fingerprint. It supplies aggregates and suppresses raw membership. `release-bundle` lists fingerprints and summary figures for named published scopes.
- `permit` takes `run`, `scope`, `purpose`, `ticket`, and `supervisor`. You may pin an expected `bulletin`. The published recovery at the configured minute must meet the floor. `gate-check` accepts the same fields and previews eligibility. An issued ticket can be read and then recorded with `permit-close` using `outcome` and an optional `note`. Withdrawal requires a note.

The examples provide components for a hand-entered trial. `demo` drives the entire product lifecycle without setup.

The staff `trace-locate` action links an observation to its worker page digest and receipt. `intake-audit` checks every receipt for a trial. For reporting at operational checkpoints, `latency-view` accepts a `milestones` list of increasing elapsed minutes and returns interval counts and remaining observed risk.
