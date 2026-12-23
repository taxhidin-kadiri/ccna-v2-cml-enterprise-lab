# Contributing

This is a portfolio project with one maintainer. Issues and pull requests are welcome, most of all CML test reports (import message, boot problems, console errors with device names, `verify_golden.yml` output).

## Rules

- **Generated files are never edited by hand.** Change `inventory/lab.yml`, a template in `generator/templates/` or the generator, then run `make build` (and `make docs` for the guides). CI fails when a build leaves a `git diff`.
- **Run before you push:** `make build lint determinism selftest validate links`. Setup: `python3 -m venv .venv && . .venv/bin/activate && make deps service-tools docs-tools`.
- **No invented output.** Device output that was not captured from a real device is labelled `SAMPLE`. A feature is Verified, Expected or Unsupported in `design/feature-support.md`, with its source.
- **Addresses and names** come from the plan in `design/ip-plan.csv`, the documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) and the domain `corp.example`. No real secrets: the lab-only credential set is the only one.
- **Original content only:** no Cisco images, no exam PDF, no third-party course files or text copied from them. Link instead.
- **Commits** follow Conventional Commits (`feat:`, `fix:`, `docs:`); one topic per pull request; fill in the pull request template.
- Every module, ticket and coverage row names its blueprint leaf IDs.

## Licences

By contributing you agree that code is licensed under [MIT](LICENSE) and documents under [CC BY 4.0](LICENSE-docs).
