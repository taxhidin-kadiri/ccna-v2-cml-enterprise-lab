# Independent QA audit (Stage 7, S7-1)

Work in progress: findings are added as the audit runs. Final summary, fixes and the gate results follow at the end.

Auditor: a new thread that did not build the project (Claude Opus 5.5, highest effort). HANDOFF.md, the validation
reports and project memory were treated as claims to check, not as evidence. Branch `s7/S7-1` from `main` 562b936.

## Baseline before any change

| Check | Result |
| --- | --- |
| `make build` then `git status` on generated paths | no difference |
| `make lint` (yamllint 1.38.0, strict) | clean |
| `make determinism` (G34, G35, G53) | 3 PASS |
| `make links` | 296 relative links, 0 broken, 29 external not fetched |
| `make validate` | 57 PASS / 0 FAIL / 1 PENDING (G58, exam date) |
| `make selftest` | 180/180 injected faults caught |

## Findings (draft)

| ID | Severity | Area | Finding |
| --- | --- | --- | --- |
| QA-01 | major | lab (M22), lab states | DAI starts with an empty DHCP snooping binding table: clients that leased before snooping was on lose ARP |
| QA-02 | major | config (WLC1), docs | `wireless config vwlc-ssc` is a privileged EXEC command but sits in the WLC1 day-0 configuration |
| QA-03 | minor | README | node table: one count wrong (sum 61), two roles in the wrong row |
| QA-04 | minor | blueprint | weak spots: no ticket for 3.2.c and 2.5.c; M19 injects no DNS record fault |
