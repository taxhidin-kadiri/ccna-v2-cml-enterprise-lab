# ccna-v2-cml-enterprise-lab

[![validate](https://github.com/taxhidin-kadiri/ccna-v2-cml-enterprise-lab/actions/workflows/validate.yml/badge.svg)](https://github.com/taxhidin-kadiri/ccna-v2-cml-enterprise-lab/actions/workflows/validate.yml)

**One reproducible 60-node Cisco Modeling Labs 2.11 lab for hands-on, troubleshooting-heavy practice of all 52 leaf items of the CCNA 200-301 v2.0 blueprint, generated from a single inventory file.**

Author: Taxhidin Kadiri. Status: version 1.1.0 (release 1.0.0 after an independent QA audit, plus real Internet access for every node) ([reports/qa-audit.md](reports/qa-audit.md), [CHANGELOG.md](CHANGELOG.md)). All checks that run without CML pass in CI. **The lab has not been booted in CML yet** (see [Testing status](#testing-status)).

![Topology of the Example Corp lab](design/topology.svg)

## What is in the repository

| What | Where |
| --- | --- |
| Golden lab (finished network) and base lab (cabled, nearly empty) for CML 2.11 | [cml/](cml/) |
| 24 practice modules (M01-M24) and a capstone that rebuilds the network from the base lab | [labs/](labs/) |
| 40 troubleshooting tickets: 20 with one fault, 14 with two, 6 exam-style with three | [tickets/](tickets/) |
| 10 packet-capture exercises (C01-C10) | [labs/captures/](labs/captures/) |
| 6 Ansible exercises (A01-A06) and the playbooks that start, verify, break and restore the lab | [labs/ansible/](labs/ansible/), [ansible/](ansible/) |
| AI-Ops: agentic AI, 20 prompt drills, 5 output reviews, a sanitiser for configurations | [ai-ops/](ai-ops/) |
| Five guides as Word and PDF files | [docs/dist/](docs/dist/) |
| Design: high-level and low-level design, IP plan, cabling, node budget, coverage matrix, feature support, risks | [design/](design/) |
| Generator and validator (Python, Jinja2) and the inventory that is the single source of truth | [generator/](generator/), [inventory/lab.yml](inventory/lab.yml) |
| Decisions with their reasons, hand-off notes, validation reports | [DECISIONS.md](DECISIONS.md), [HANDOFF.md](HANDOFF.md), [reports/](reports/) |

The configurations, both CML files, the labs, the tickets and the guides are **generated** from `inventory/lab.yml` and the templates in `generator/templates/`. Change the inventory or the generator, never a generated file; CI fails when a build leaves a difference.

## Coverage of CCNA 200-301 v2.0

Every module, ticket and row of [design/coverage-matrix.csv](design/coverage-matrix.csv) names the blueprint leaf IDs it covers. The blueprint is the official Cisco exam topics document, which is not included here ([link](https://www.cisco.com/go/ccna)).

| Domain | Weight | Leaf items | Modules |
| --- | --- | --- | --- |
| 1.0 Network Infrastructure and Connectivity | 25 % | 10 | M01-M07 |
| 2.0 Switching and Network Access | 25 % | 15 | M08-M13 |
| 3.0 IP Routing | 20 % | 10 | M14-M16 |
| 4.0 Network Services and Security | 20 % | 11 | M17-M22 |
| 5.0 AI, and Network Operations and Management | 10 % | 6 | M23-M24, AI-Ops |

Topics outside v2.0 (for example NTP) appear only as plumbing and are labelled "beyond v2.0".

## Nodes and images

60 nodes: 20 licence-counted Cisco devices and 40 auxiliary nodes. Total 59,264 MiB RAM and 61 vCPU (budget: 75 GB, [design/node-budget.csv](design/node-budget.csv)). The topology has an Internet block, a headquarters (edge and DMZ, core and access, data centre, endpoints, wireless beta), two branches and one teleworker router (SOHO1).

| Node type | Count | Counted | Used for |
| --- | --- | --- | --- |
| IOL (`iol-xe`) | 9 | yes | routers |
| IOL-L2 (`ioll2-xe`) | 8 | yes | switches |
| Catalyst 9800-CL (`cat9800`) | 1 | yes | wireless controller (beta) |
| Wireless AP | 2 | yes | access points |
| Alpine | 19 | no | PCs, phones, printers, IPv6 and guest hosts, mail server, remote user, validation host |
| Ubuntu | 5 | no | servers (Ansible, two DNS, SFTP, hypervisor host) |
| Containers (dnsmasq, nginx, FreeRADIUS, TACACS+, syslog-ng, net-tools) | 9 | no | network services |
| Desktop, Server (IoT device), WAN Emulator, Wireless Client (2), Unmanaged Switch, External Connector | 7 | no | admin desktop, IoT device, impairment, wireless clients, out-of-band connectivity |

Licence counting of the containers and APs are documented in [DECISIONS.md](DECISIONS.md) (D-104, D-105, D-129). IOL images ship with CML; Cisco images are not part of this repository. Feature support per image is classified Verified / Expected / Unsupported in [design/feature-support.md](design/feature-support.md). Nothing is classified Verified from a CML run yet.

## Quick start

You need CML 2.11 with a licence for 60 nodes and a host with about 59 GB RAM for the nodes. Details and screenshots-free steps: [docs/IMPORT-AND-BOOT.md](docs/IMPORT-AND-BOOT.md).

1. **Size it.** Paste `cml/ccna-v2-ent60-golden.yaml` into the [CML sizing calculator](https://ciscolearning.github.io/cml-sizer/).
2. **Import.** In CML choose Import and select `cml/ccna-v2-ent60-golden.yaml` (use `cml/ccna-v2-ent60-base.yaml` for the capstone).
3. **Boot in waves.** Start the nodes in the six boot waves of the document; wait for each wave before the next.
4. **Verify.** On ANSIBLE1 run `ansible-playbook playbooks/verify_golden.yml`. Then start with [module M01](labs/M01-interfaces-and-cables/) or a ticket from [tickets/](tickets/).

Rebuild everything locally:

```console
python3 -m venv .venv && . .venv/bin/activate
make deps service-tools docs-tools
make build lint determinism selftest validate
```

## Lab-only credentials

The lab is isolated and the passwords are published on purpose. **Never reuse them on real equipment.** Example: user `labadmin`, password `LabOnly-Admin-2027`. The full set (TACACS+, RADIUS, SNMPv3, Wi-Fi, Linux) is in the `credentials` block of [inventory/lab.yml](inventory/lab.yml). The lab uses addresses from the documentation ranges and the domain `corp.example` only.

## Index

- **Modules:** [labs/](labs/) (each module has a README, a verify file and a solution).
- **Capstone:** [labs/capstone/](labs/capstone/) (13 devices, 3 phases of 120 minutes, scored out of 100).
- **Tickets:** [tickets/README.md](tickets/README.md) lists T01-T40 with levels and blueprint IDs.
- **Captures:** [labs/captures/](labs/captures/). **Ansible:** [labs/ansible/](labs/ansible/). **AI-Ops:** [ai-ops/README.md](ai-ops/README.md).
- **Guides:** `01-Lab-Guide`, `02-Command-Reference`, `03-Troubleshooting-Workbook`, `04-Troubleshooting-Solutions`, `05-Exam-Map-and-Study-Plan` in [docs/dist/](docs/dist/). Workbook and solutions are separate files so you can try a ticket first.

## Automation and CI

The workflow [validate.yml](.github/workflows/validate.yml) runs on every pull request and every push to `main`: yamllint, a rebuild that must leave no `git diff`, the determinism check (two builds byte-identical), the gate self-test (injected faults must fail their gate), the spec gates (`make validate`, including `ansible-lint` and `ansible-playbook --syntax-check`) and a link check (`make links`). Run the same commands locally first: see Quick start.

## Skills demonstrated

- **NOC and troubleshooting:** 40 graded fault scenarios with evidence, a method, and solutions that name the proving output line.
- **Network administration:** VLANs, Rapid PVST+, LACP, HSRP/VRRP, OSPFv2/v3, NAT/PAT, ACLs, Layer 2 security, AAA, SNMP, syslog, DHCP, DNS, IPv6, IPsec concepts, wireless.
- **Automation:** Python and Jinja2 generator, a validator with 59 gates (G01-G59), Ansible playbooks with ansible-lint, determinism checks, CI.
- **AI-assisted operations:** documented prompts, review of model output, data sanitising ([docs/ai-build-process.md](docs/ai-build-process.md)).

## AI-assisted, human-validated

This project was built with Claude (Anthropic) working as a team of sessions under written rules ([docs/ai-build-process.md](docs/ai-build-process.md)): a specification, stage briefs, quality gates, and one pull request per work package that the owner reviews and merges. Claude wrote the generator, the templates and the text; the owner set the requirements, approved the design and merged every pull request.

### Testing status

- **Done:** schema validation of both CML files against the reference export, address and VLAN consistency, configuration cross-checks, service files checked with the real daemons' syntax checkers, Ansible playbooks run against simulated devices, determinism and self-test. These prove consistency, not device behaviour.
- **Pending:** importing and booting the lab in CML, `verify_golden.yml`, the modules, the tickets and the capstone on real IOL nodes. Until the owner reports a CML test as PASS, treat all device output in the documents as **SAMPLE** or Expected, as labelled in each file.
- The gate for the exam date (G58) stays PENDING until a date is set in the study plan.

## Roadmap

1. Owner CML tests of Stages 2 to 4 and fixes (fix loop, versions 1.x). Release 1.0.0 is the audited state before these tests.
2. Calendar in the study plan once the exam date is known.
3. Later: verify the wireless beta nodes; tickets for the weak spots of the audit (host route 3.2.c, PortFast 2.5.c, a DNS record fault in M19); more tickets from test feedback.

## Disclaimer

This is an independent educational project. It is not affiliated with, endorsed by or sponsored by Cisco Systems, Inc. Cisco, CCNA, Cisco Modeling Labs and IOS XE are trademarks of Cisco Systems, Inc. No Cisco software, images or exam material is included; you need your own CML licence. The configurations are examples for a lab, not production advice.

## Licence

Code (generator, templates, playbooks, scripts, workflow): [MIT](LICENSE). Documents (guides, labs, tickets, design, text in this repository): [CC BY 4.0](LICENSE-docs). See [CONTRIBUTING.md](CONTRIBUTING.md).
