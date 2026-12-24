# How the lab was built with AI

This page records how Claude (Anthropic) was used to build this repository, and what a reader can check. It is evidence for blueprint objectives 5.1 (differences between predictive and generative AI) and 5.2 (the impact of AI on network operations): it shows generative AI used on a network-engineering task, with its limits and the controls that were needed. The exercises themselves are in [ai-ops/](../ai-ops/README.md).

Nothing here claims that the lab works on real devices. No CML test has been run yet (see the README, "Testing status").

## Roles

| Role | Who | Does |
| --- | --- | --- |
| Owner | the author | sets requirements, approves the design, merges every pull request, runs the CML tests |
| Coordinator | one Claude session | plans each stage, starts one work package at a time, checks each report against the stage exit criteria, keeps project memory |
| Thread | one Claude session per work package | reads the rules, works on its own branch, runs the gates, opens one pull request |
| CI | GitHub Actions | repeats the gates on every pull request |

## Written rules

- A specification (requirements, environment, conventions, quality gates, hand-off protocol) and stage briefs (work packages, outputs, exit criteria) were written first. They outrank the model's habits: when two sources conflict, the higher one wins and the conflict is recorded in [DECISIONS.md](../DECISIONS.md).
- Technical rules guard against typical model errors: never invent device output, feature support, command syntax or interface names. Output not captured from a real device is labelled SAMPLE. Every feature is classified Verified, Expected or Unsupported with a source and a fallback ([design/feature-support.md](../design/feature-support.md)).
- Generated files are never edited by hand. The inventory, the templates and the generator are the only inputs, so every claim in a document can be traced to one value and rebuilt.

## Controls

1. **Gates.** `generator/validate.py` runs 59 gates (G01-G59): the CML YAML against the reference export, node and RAM budget, address and VLAN consistency, STP root against FHRP, OSPF scope, ACL/NAT/AAA references, configuration syntax of the real service daemons, coverage of all 52 blueprint leaf items, determinism, hygiene (secrets, public addresses, third-party files) and the content of each guide.
2. **Self-test.** `generator/selftest.py` injects known faults into a scratch copy; each must make its gate fail. A gate that cannot fail proves nothing.
3. **Determinism.** Two builds must be byte-identical and a fresh build must leave no `git diff`.
4. **Human review.** One pull request per work package, a filled template with gate results, merged by the owner. The design was reviewed by the owner before the build (stage 1 review, [reports/design-review-stage1.md](../reports/design-review-stage1.md)).
5. **Memory and hand-off.** Each package updates [HANDOFF.md](../HANDOFF.md) and DECISIONS.md, so the next session starts from written facts, not from the model's recollection.

## What each stage produced

| Stage | Pull requests | Output |
| --- | --- | --- |
| 0 Pre-flight | #1 | toolchain check, repository skeleton |
| 1 Design | #2 | high-level and low-level design, IP plan, node budget, coverage matrix, feature support, risks |
| 2 Build | #3-#5 | generator, configurations, golden and base CML files, service files, boot guide, `verify_golden.yml` |
| 3 Modules | #6-#12 | start states, 24 modules, capstone |
| 4 Tickets, Ansible, AI-Ops | #13-#17 | 40 tickets, 10 capture exercises, 6 Ansible exercises, AI-Ops |
| 5 Documentation | #18-#22 | five guides (Word and PDF) |
| 6 Packaging | #23 | README, licences, contributing guide, link check |
| 7 Independent QA | the Stage 7 pull request | audit by a new session that did not build the lab: all gates again, blueprint, configurations, a seeded sample of 10 modules and 10 tickets, documents, repository; two major findings fixed, release 1.0.0 ([reports/qa-audit.md](../reports/qa-audit.md)) |

Validation reports for each stage are in [reports/](../reports/).

## What went wrong, and how it was handled

- Where the specification and a vendor document disagreed (for example the CML licence counting of access points), the project recorded the conflict and the choice instead of silently picking one (D-105, D-129).
- Sources that could not be read (some cisco.com pages were blocked in the build environment) were replaced by another copy of the same guide or marked as not verified; they were not filled in from memory.
- The independent audit found two errors that every gate had passed, because both are about device behaviour rather than consistency: a 9800 command in the wrong mode inside a configuration file, and DAI enabled before the DHCP clients had bindings. Both were fixed in the generator, and the gates learned the new commands (D-311, D-312).
- Because the build sessions cannot reach a CML server, behaviour on real nodes is open. This is stated in every guide and in the README, and the CML test results come back through a fix loop.

## Lessons for network operations

- Generative AI is fast at producing configuration and documentation, and wrong in plausible ways. The useful part of this project is not the model but the checks around it: rules, gates, a reviewer, and an honest label on everything unverified.
- Treat model output as a draft of a change request: review, test in a lab, then deploy. The prompt drills in [ai-ops/prompt-drills.md](../ai-ops/prompt-drills.md) practise this, including removing addresses and secrets before a configuration is shown to an AI service ([ai-ops/sanitize.py](../ai-ops/sanitize.py)).
