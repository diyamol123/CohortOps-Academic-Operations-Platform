# Phase closure record

- Phase and review date
- Decision owner and reviewer
- Reviewed commit, data migration revision, configuration versions and fixture ID
- Previous closed-phase Repomix and fresh reviewed-source Repomix
- Scope implemented and any contract deviations
- Environment, commands, exit codes and repeat instructions
- Evidence index keyed to acceptance case IDs
- Regression checks and alternate entry points reviewed
- Open failures or limitations with owner, operational impact and exit condition
- Decision: Pass, Pass with documented limitations, Rework, or Blocked
- Next phase and dependency status

An authorized reviewer signs closure after verifying evidence across the normal entry point and durable state. A limitation may be accepted only if it leaves required invariants intact and the next phase can safely rely on the result. Authorization failures, unsupported findings published as facts, duplicate external effects and contradictory audit records require correction. Keep credentials, raw access tokens and personal learner data out of evidence. Use synthetic screenshots and redacted artifacts.
