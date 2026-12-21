# live_proof_m12

Why mechanism M12 (lead hand-off) of the murmuration-software live proof stayed PARTIAL: run 4's successor lead
filed no ledger `restart` record.

## Documents

### Round 00

| Document | Type | Latest |
|:--|:--|:--|
| [00-m12_restart_record_observation_v0.md](00-m12_restart_record_observation_v0.md) | observation | yes |

`evidence/offline_restart_check.txt`: `ledger.file_restart` run on run 4's stored transcripts, into a scratch ledger.

## Status

- Verdict: not a plugin code defect and not caused by Candler's layout. The cause is the kit prompt (it asked only for
  the workers' restarts), plus a failed search by the model for the worker transcripts, on a step that gives no
  location for them.
- No fix was committed. The options (record transcript paths in the registry, state the location rule, re-run M12
  with a corrected kit prompt) are listed for Eliott.
