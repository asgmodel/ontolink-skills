# OntoLink Skills & Knowledge Orchestration

**Ontology-mediated project execution, from discovery to monitoring.**

[![Validate OntoLink distribution](https://github.com/asgmodel/ontolink-skills/actions/workflows/check.yml/badge.svg)](https://github.com/asgmodel/ontolink-skills/actions/workflows/check.yml)
![version](https://img.shields.io/badge/version-1.5.0-2563eb)
![python](https://img.shields.io/badge/python-3.10%2B-0f766e)
![dependencies](https://img.shields.io/badge/runtime%20deps-stdlib%20only-64748b)

OntoLink is one self-contained coordinator package with seven embedded phase skills. A shared OWL model connects them to a persistent project knowledge graph.

For each step it returns only what the agent needs: the current task, its direct dependencies, its contracts and its evidence. An agent can therefore continue work across sessions without reloading every skill or the whole project history.

Each part has one job:

- **The coordinator** manages the workflow.
- **The phase skills** give the procedure for each stage.
- **Your engineering tools** (and any optional specialist skills) do the actual implementation, testing and delivery.

---

## Contents

- [What's new in 1.5.0](#whats-new-in-150)
- [Project ontology and selective context](#project-ontology-and-selective-context)
- [Ontology update cycle](#ontology-update-cycle)
- [The eight skills](#the-eight-skills)
- [Storage model: graph for routing, JSON for detail](#storage-model-graph-for-routing-json-for-detail)
- [Project knowledge and completion](#project-knowledge-and-completion)
- [Installation](#installation)
- [First use and everyday operation](#first-use-and-everyday-operation)
- [Project adapter commands](#project-adapter-commands)
- [Core mediator: commands and options](#core-mediator-commands-and-options)
- [Optional Project Intelligence](#optional-project-intelligence)
- [Update skills while keeping project data](#update-skills-while-keeping-project-data)
- [Troubleshooting](#troubleshooting)
- [Performance and token use](#performance-and-token-use)
- [Prompts for coding agents](#prompts-for-coding-agents)
- [Comparison with other skills and Markdown](#comparison-with-other-skills-and-markdown)
- [Package layout and Python files](#package-layout-and-python-files)
- [Frequently asked questions](#frequently-asked-questions)
- [References and validation](#references-and-validation)
- [ملخص بالعربية](#ملخص-بالعربية)

---

## What's new in 1.5.0

1.5.0 combines the lean task ontology (one JSON record per task, task search, focused context, adaptive 1/3/7-task scaffolding) with the full documentation that `main` had. It also adds the following:

| Area | Change |
| --- | --- |
| **Speed** | An indexed RDF store and linear validation. With 900 tasks, `validate` + `context` went from ~24 s to **0.03 s** |
| **Tokens** | Compact JSON output by default (`--pretty` to indent). The context packet is **0.7 KB** (2.6 KB on 1.3), and `record` returns a compact packet for the next task |
| **Safety** | Locks record their owner. A new `unlock` command removes only locks whose process has died. `--dry-run` shows what would be created before any file is written |
| **Setup** | In-place wiring for npx installs. `--host-files` chooses which instruction files to touch (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, or `none`) |
| **Clarity** | Short, readable error messages instead of tracebacks or echoed payloads. A rewritten coordinator skill with a troubleshooting section |

Full details are in [CHANGELOG.md](CHANGELOG.md). Existing projects need no migration: the vocabulary, SHACL shapes and task JSON v4 are unchanged.

---

## Project ontology and selective context

![Project inputs, ontology relationships, selective context and agent workflows](docs/assets/project-ontology.jpg)

This is a conceptual view of how project knowledge feeds selective context. The [record contract](skills/ontolink-skills/references/record-contract.md) defines the exact runtime fields and validation rules. The benefits shown at the bottom of the image are design goals: actual token savings and error reduction depend on the workload and are not guaranteed.

## Ontology update cycle

![OntoLink execution cycle: shared ontology and project state feed a focused context, which routes phase work through evidence and guarded records](docs/assets/ontolink-overview.svg)

The execution cycle has three responsibilities:

1. **Model and state.** The shared `ontolink.owl` defines classes, relationships, phase order, required outcomes and skill routing. Each project keeps its own facts and execution state in its `knowledge.owl`, with one detail file per task under `.ontolink/tasks/`. The shared model and the project state are separate files with separate roles.
2. **Context and execution.** The coordinator asks the Python mediator for context. The packet names the eligible task, its phase skill, its dependencies, linked artifacts and completion gates. The agent then reads that phase's instructions and the relevant source, and does the work with the tools it has.
3. **Evidence and persistence.** The agent records factual changes along with the current hashes of artifacts and proof files. Before accepting an update, the mediator checks the revision, structure, provenance and workflow gates. It commits accepted changes atomically under a lock, and the fresh packet then guides the next task.

The ontology is semantic data. The mediator applies the operational guards: the file format does not execute code or enforce a workflow on its own. The runtime supports a constrained named-node RDF/XML representation, not general OWL reasoning.

## The eight skills

| Order | Skill | Required outcome |
| --- | --- | --- |
| Coordinator | [ontolink-skills](skills/ontolink-skills/SKILL.md) | Canonical knowledge, routing and handoffs |
| 1 | [ontolink-discovery](skills/ontolink-skills/skills/ontolink-discovery/SKILL.md) | Requirements and acceptance criteria |
| 2 | [ontolink-architecture](skills/ontolink-skills/skills/ontolink-architecture/SKILL.md) | Reviewed architecture and contracts |
| 3 | [ontolink-planning](skills/ontolink-skills/skills/ontolink-planning/SKILL.md) | Execution plan and dependencies |
| 4 | [ontolink-implementation](skills/ontolink-skills/skills/ontolink-implementation/SKILL.md) | Working implementation |
| 5 | [ontolink-verification](skills/ontolink-skills/skills/ontolink-verification/SKILL.md) | Current verification evidence |
| 6 | [ontolink-delivery](skills/ontolink-skills/skills/ontolink-delivery/SKILL.md) | Authorized delivery and handoff |
| 7 | [ontolink-monitoring](skills/ontolink-skills/skills/ontolink-monitoring/SKILL.md) | Observed health and follow-up work |

Phase order is enforced whenever work is accepted. A later phase cannot become READY or DONE while an earlier phase is unfinished.

The first run sizes the workflow to the project:

- **small**: 1 starter task;
- **medium**: 3 starter tasks (discover, build, verify);
- **large**: 7 phase tasks.

Specialist engineering skills (`engineering_candidates` in the packet) are optional adapters, and an agent should use one only if it is actually installed. OntoLink does not replace their capabilities or require a particular application stack.

## Storage model: graph for routing, JSON for detail

![knowledge.owl stores routing and links; one JSON file per task stores detail; agents search, focus, work and record](docs/assets/storage-model.svg)

```text
app/
  knowledge.owl                 # project, task summaries, unique links, task-JSON SHA-256
  .rule/ONTOLOGY-FIRST.md       # policy read by agents
  .rule/ontolink.py             # project adapter: start / search / context / focus / record / unlock
  .ontolink/
    tasks/
      task-discover.json        # one complete, current record per task (v4)
```

- **`knowledge.owl`** stores concise titles, status, phase, owner, unique dependencies and a SHA-256 link to each task file. It never stores long problem statements or implementation plans.
- **Task JSON v4** holds `properties`, a single `relationships` map, an optional deep `description` (`context`, `problem`, `objective`, `scope`, `approach`, `acceptanceCriteria`, `constraints`, `notes`) and optional sections:
  - files and proofs: `files`, `proofs`, `evidence`;
  - signals: `blockers`, `warnings`, `risks`;
  - decisions and inputs: `decisions`, `requirements`;
  - results: `testResults`, `steps`, `reports`, `communication`;
  - assessments: `confidence`, `likelihood`.
  
  Empty sections are omitted, and only the latest update is kept. See the [record contract](skills/ontolink-skills/references/record-contract.md) and the [template](skills/ontolink-skills/assets/task-template.json).
- **Optional folders.** `records/`, `proofs/`, `archive/` and `events/` under `.ontolink/` are virtual until real content needs them. `record --save-record` writes a small operation receipt only when one is requested. Never create `.ontolink/evidence/`: evidence and proof references live in the task JSON, and the actual logs stay at their original paths.
- **Format choice.** RDF/OWL handles relationships and routing, JSON stores one current task snapshot, and Markdown documents the process.

## Project knowledge and completion

The graph represents requirements, contracts, tasks, dependencies, decisions, artifacts, evidence, blockers, warnings, recommendations, actors and communications. Relationships such as `dependsOn`, `usesArtifact` and `derivedFrom` connect work to its inputs. When an upstream change is recorded, those links reopen the affected tasks and mark dependent artifacts STALE.

A task becomes `DONE` only when all of the following hold:

- its required outcome has current `PASS` evidence;
- the earlier phases are complete;
- no blocking signal is open.

Evidence points to a local proof file and records exact SHA-256 hashes for both the proof and its target artifact. **Agents must still check that the proof demonstrates the claimed outcome: matching hashes alone do not establish correctness.**

The packet reports three different measures, and none of them closes a task or overrides a blocker:

- **Progress** is the accepted task weight.
- **Confidence** is how strongly the evidence supports a claim.
- **Likelihood** concerns a named event over a stated time horizon.

Recording a message does not send it. A sent-message record requires a real external receipt and an authorized communication action.

## Installation

Requirements:

- Python 3.10+ (standard library only at runtime);
- Node.js 22.20+ if you install with npx.

### Option A: Skills CLI (npx)

```sh
npx skills add asgmodel/ontolink-skills --skill ontolink-skills
```

The package includes all seven nested phases, scripts, rules and references, and you choose the agents in the installer. Installing a skill does **not** run any project setup. To add project integration, run the bundled installer from the folder npx used. The package is wired up in place, with no second copy:

```sh
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills --dry-run
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills
```

### Option B: distribution checkout

```sh
git clone https://github.com/asgmodel/ontolink-skills.git /path/to/ontolink-distribution
python /path/to/ontolink-distribution/skills/ontolink-skills/scripts/project_setup.py \
  --project /path/to/my-project --skills-dir .agents/skills
```

### What setup does

| Step | Behaviour |
| --- | --- |
| Validate | Checks the bundle, and validates any existing graph with the incoming mediator before touching anything |
| Package | Copies `skills/ontolink-skills/` with all seven phases into `--skills-dir`, or wires it in place when it is already there |
| Rules | Copies `.rule/ONTOLOGY-FIRST.md` and `.rule/ontolink.py` into the project |
| Host files | Adds a managed block containing the exact `start` command to `AGENTS.md`, and to `GEMINI.md` / `CLAUDE.md` only if they already exist. `--host-files AGENTS.md,CLAUDE.md` chooses explicitly; `--host-files none` touches none of them |
| Backups | Saves every replaced file under `.ontolink/archive/setup-*`, and rolls back if anything fails |
| State | Creates or reuses `knowledge.owl`, and checks that existing graph bytes did not change |

`--dry-run` lists everything setup would write and changes nothing. If the project already has a state file at a non-default path, pass `--state relative/path.owl`. Old installs that kept the phases as separate sibling folders are migrated into the single package, and their local edits stay in the backup.

## First use and everyday operation

On the first run in a project, OntoLink creates `knowledge.owl`, or validates and reuses the existing one. Preview the first run so you know which files will be created:

```sh
S=.agents/skills/ontolink-skills          # or .claude/skills/ontolink-skills
python .rule/ontolink.py start --root . --skill-root $S --dry-run
python .rule/ontolink.py start --root . --skill-root $S
```

Bootstrap derives the project identity from the directory name and proposes a scale. Existing graph bytes and progress are always preserved. An explicitly configured state file stays authoritative: never initialize a second graph to clear an error.

The daily loop:

```sh
python .rule/ontolink.py search  --root . --skill-root $S --query "SQL login" --limit 5
python .rule/ontolink.py context --root . --skill-root $S --task task-build
# ... do the real work, run the checks ...
python .rule/ontolink.py record  --root . --skill-root $S \
  --json '{"id":"task-build","type":"Task","lastUpdate":"Login endpoint implemented"}' \
  --expected-revision 3
```

Read the returned `workflow_skill` and the relevant source before acting. The graph helps you navigate, but it does not replace reading the code. If no task is eligible, deal with the reported dependency or blocker first.

Use the revision you just observed for each write. On a revision conflict, reread and reconcile. If a record committed but the refresh failed, rerun `context` instead of resubmitting. Keep invalid state and active locks as they are: do not reset or bypass them.

## Project adapter commands

`.rule/ontolink.py` is what agents call day to day. Every subcommand accepts `--root`, `--skill-root` (required), `--state` and `--pretty`.

| Command | What it returns | Options |
| --- | --- | --- |
| `start` | Bootstrap or reuse state, plus the first packet and the scale proposal | `--dry-run` (preview, writes nothing), `--index` (build the optional code index) |
| `search` | Up to 20 tasks as `id/title/status/phase` only, ranked locally in English and Arabic | `--query` (required), `--limit` (default 5) |
| `context` | Compact validated packet for `--task`, or for the next eligible task | `--task`, `--full` (backward-compatible packet with the task index) |
| `focus` | Targeted task packet with direct integrity checks | `--task` (required), `--budget` (default 2000), `--strict` (full validation first) |
| `record` | Commit one record, then return a compact packet for the next task | `--json` or `--input`, `--expected-revision` (required), `--save-record` |
| `unlock` | Remove stale locks left by crashed processes | `--force` (also remove locks whose owner cannot be verified) |

All output is single-line JSON, so agents pay for no whitespace. Add `--pretty` when a person will read it.

## Core mediator: commands and options

`skills/ontolink-skills/scripts/mediator.py` is the core engine for project state, routing, evidence checks and guarded writes. The adapter calls it, and direct calls remain available for explicit control:

```sh
ONTO_MEDIATOR="/actual/path/to/ontolink-skills/scripts/mediator.py"
ONTO_STATE="/absolute/path/to/project/knowledge.owl"
```

| Command | Responsibility | Required options |
| --- | --- | --- |
| `bootstrap` | Create, or validate and reuse, `<root>/knowledge.owl`, and return context | none (set `--root` explicitly) |
| `init` | Deliberately create a new, named state; refuses to overwrite an existing file | `--project`, `--title`, `--output` |
| `context` | Validate state and return the selected task, phase skill, dependencies, evidence and gates | `--state` |
| `record` | Upsert one JSON record, apply dependency impact and commit under the revision guard | `--state`, `--json`/`--input`, `--expected-revision` |
| `validate` | Check structure, local provenance and workflow rules without modifying state | `--state` |

**`bootstrap`**:

- `--root PATH` (defaults to the current directory);
- `--project ID` and `--title TEXT` (these apply only to new state);
- `--dry-run` (returns `would_create` and writes nothing).

Existing state is validated and reused without resetting progress. Bootstrap always uses `<root>/knowledge.owl`, so for a custom state path, query that state directly instead.

**`init`**:

- `--project` takes a lowercase letter or digit followed by lowercase letters, digits or hyphens, up to 64 characters;
- `--scale small|medium|large` (default `small`).

Use `init` as a deliberate alternative to bootstrap, not as an extra step for an existing project.

**`context`**:

- `--task ID` focuses on one task, including a blocked one;
- `--compact` gives the output-focused projection;
- `--budget N` (default 4000) is a bytes/3 estimate, not a provider token count. Mandatory facts are kept, and overflow is reported rather than evidence or blockers being dropped silently.

A context query never rewrites canonical state.

**`record`**:

- `--json '{...}'` or `--input file.json` supplies one record in the [record contract](skills/ontolink-skills/references/record-contract.md) format;
- `--expected-revision N` must equal the current graph revision.

A successful write increments the revision and returns `revision`, `recorded`, `task_records_updated` and `invalidated`. Dependency changes can reopen tasks and mark dependent artifacts stale. Invalid records, unmet gates, revision conflicts and active locks are never bypassed. A direct `record` does not refresh context, so run `context` afterwards, or use the adapter, which does it for you.

**`validate`** checks:

- graph structure and project membership;
- dependency references and cycles;
- phase and status rules;
- artifact and proof hashes, task-JSON hashes;
- blockers and evidence gates.

On success it returns `status: VALID`. It does not prove that a log demonstrates correctness, authenticate external receipts, or repair or migrate state.

**Global options.** `--ontology PATH` (default: the bundled `assets/ontolink.owl`) and `--pretty` go **before** the command:

```sh
python "$ONTO_MEDIATOR" --pretty --ontology /path/to/ontolink.owl context --state "$ONTO_STATE"
python "$ONTO_MEDIATOR" record --help
```

Use a custom ontology only when it is compatible with the project's vocabulary and workflow. It is not a way around completion gates.

## Optional Project Intelligence

For large or unfamiliar codebases, `scripts/project_intelligence.py` builds a generated code index at `.ontolink/index/project-index.json`. The index lists files with hashes and lightweight symbols, and is searched with local BM25. It never modifies `knowledge.owl`, never counts as evidence, and can be rebuilt at any time. Agent tooling folders (`.agents`, `.claude`, `.rule`, …) are excluded.

| Command | Purpose |
| --- | --- |
| `index [--changed PATH …]` | Build the index, or refresh it incrementally |
| `search --state --query [--tasks-only]` | Ranked hits from the canonical graph plus the index |
| `focus --state --task [--strict]` | Targeted task packet |
| `context --state --query [--task]` | Mediator packet plus a budgeted `project_intelligence` section |

Enable it with `start --index`. Details: [project-intelligence.md](skills/ontolink-skills/references/project-intelligence.md).

## Update skills while keeping project data

**npx installs:**

```sh
npx skills update ontolink-skills --project
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills
```

**Copied installs.** Stop active agent work first, then run:

```sh
git -C /path/to/ontolink-distribution pull --ff-only origin main
python /path/to/ontolink-distribution/skills/ontolink-skills/scripts/project_setup.py \
  --project /path/to/my-project --skills-dir .agents/skills
```

Setup protects the existing project in several ways:

- It validates the existing graph with the incoming mediator before replacing the package.
- It backs up the files it replaces and refreshes context.
- It checks that the graph bytes did not change.
- It keeps recorded knowledge, task records, proof files, generated artifacts and application source.

If copying or refreshing fails, setup restores the replaced files. Invalid state or an incompatible future data format stops the update, because setup does not perform automatic schema migrations. Resolve local Git changes before pulling rather than discarding them.

Older graphs (v2/v3 task JSON, or legacy auto-generated Event nodes) stay readable and are migrated as tasks change. Never copy a bundled example graph over the application's canonical state.

## Troubleshooting

| Message | What to do |
| --- | --- |
| `Revision conflict: expected N, found M` | Run `context` again, reconcile, then retry with revision M |
| `State is locked by another OntoLink writer (pid …)` | Wait. If nothing is running, run `ontolink.py unlock`, which removes only locks whose process is dead. Use `--force` only when the owner cannot be verified (another host, or Windows) |
| `Another OntoLink session is active` | Same as above, for `.ontolink/session.lock` |
| `Record COMMITTED … refresh failed` | The write succeeded. Run `context` and do **not** resubmit |
| `Task JSON missing or changed` | A file in `.ontolink/tasks/` was edited or deleted by hand. Restore it from Git; never delete state |
| `Earlier phase is incomplete` | Finish the earlier phase's task first. This guard is intended |
| `DONE task lacks current evidence …` | Record an `Artifact` and a PASS `Evidence` with matching hashes, then link the artifact to the task through `usesArtifact` |

## Performance and token use

![Measurements: instructions 18.5 to 7.0 KB, context packet 2.6 to 0.7 KB, 900-task validation 24 s to 0.03 s](docs/assets/benchmarks.svg)

| Measure (40-file sample project) | `main` 1.3 | lean 1.4 | **1.5** |
| --- | ---: | ---: | ---: |
| Instructions loaded (coordinator + policy + one phase) | 18.5 KB | 7.4 KB | **7.0 KB** |
| `context` packet | 2.6 KB | 2.1 KB | **0.7 KB** |
| `validate` + `context`, 900 tasks | — | ~24 s | **0.03 s** |

The savings come from selective retrieval and compact output, not from OWL being inherently smaller than Markdown. The figures are byte counts, not provider token counts, so measure your own usage before quoting savings.

The repository also includes a reproducible storage-format benchmark: four synthetic, equivalent task sets (8, 40, 200 and 900 tasks) in RDF, JSON and Markdown. It parses each set, retrieves the selected task and its dependencies, decides READY/BLOCKED, writes a work order and verifies its SHA-256:

```sh
python scripts/benchmark_storage_formats.py --out /tmp/ontolink-benchmark --repeats 100
```

In that benchmark focused retrieval cut packet size by 73–99% compared with sending the full task set. Structured Markdown was the smallest format, JSON generally parsed fastest, and RDF/XML kept explicit semantic relations at the cost of more bytes. The benchmark measures deterministic fixture fidelity, not LLM hallucination or response time.

## Prompts for coding agents

These prompts need an agent with Git access, Python execution and permission to write the target project. Replace the example paths.

**Install**

```text
Install OntoLink Skills from https://github.com/asgmodel/ontolink-skills.git for
/absolute/path/to/my-project. Read the README and skills/ontolink-skills/.rule/ONTOLOGY-FIRST.md.
Resolve this host's project skill directory, run project_setup.py with --dry-run and show me
the plan, then run it for real with --project and --skills-dir. Honor any existing explicit
canonical state with --state. Preserve project data, user instructions and unrelated skills.
Report the installed paths, backup location, current revision and any failure.
```

**Update**

```text
Update OntoLink for /absolute/path/to/my-project. Identify the installation method (npx or
copied), skill directory and canonical state. Pause active writers, inspect local changes and
update without discarding work. Rerun project_setup.py against the existing project, passing
--state when configured. Preserve graph bytes, task records, proofs and application files.
Keep backups and stop on compatibility errors; do not reset state or invent a migration.
Report versions, new commands and any host-required reload.
```

**Start or resume**

```text
Use $ontolink-skills for this project. Follow .rule/ONTOLOGY-FIRST.md. If knowledge.owl does
not exist, run start --dry-run and tell me what will be created before running start. Use
search and context --task to load only the current task, read its phase skill and the relevant
source, do the authorized work, and record factual changes with the observed revision.
Preserve the project's architecture and user changes.
```

## Comparison with other skills and Markdown

| Aspect | OntoLink Skills | A specialist engineering skill | Markdown project notes |
| --- | --- | --- | --- |
| Main role | Coordinate phases and persistent project knowledge | Perform a domain task with its tools | Explain decisions and context |
| Continuity | Canonical graph, revisions, one record per task | Depends on the skill | Depends on what is recorded and reread |
| Dependencies | Explicit relationships and phase acceptance gates | Depends on the skill | Usually described in prose or links |
| Evidence | Artifact/proof hashes and workflow guards | Depends on the skill | Described or linked |
| Best use | Coordinating a project across phases and sessions | Implementing or verifying concrete outcomes | Human-readable rationale |

These responsibilities complement each other; the table is not a ranking. OntoLink coordinates specialist skills without replacing them, and Markdown remains useful alongside the graph for long explanations.

## Package layout and Python files

Install or copy `skills/ontolink-skills/` as one complete directory. The coordinator reads the selected bundled phase from its catalog, so no separate phase installation is needed.

| Path within `skills/ontolink-skills/` | Contents |
| --- | --- |
| `SKILL.md` | Coordinator entry point |
| `skills/` | Seven phase skills, each with `SKILL.md` and `agents/` metadata |
| `.rule/` | Project policy (`ONTOLOGY-FIRST.md`) and adapter (`ontolink.py`) |
| `scripts/` | Runtime, installer and regression suites |
| `references/` | Operational contracts and guides |
| `assets/` | Ontology, SHACL shapes, catalog, task template, provenance and examples |
| `agents/` | Coordinator UI metadata |

### Coordinator runtime (`skills/ontolink-skills/scripts/`)

| File | Responsibility |
| --- | --- |
| [mediator.py](skills/ontolink-skills/scripts/mediator.py) | Core engine: bootstrap, init, context, record, validate. Selects eligible tasks, computes progress, checks blockers and evidence, invalidates dependent work, and guards atomic revisioned writes with owned locks |
| [rdf_store.py](skills/ontolink-skills/scripts/rdf_store.py) | Constrained named-node RDF/XML store with indexed lookups. Not a general OWL reasoner |
| [task_contract.py](skills/ontolink-skills/scripts/task_contract.py) | Single source of truth for task JSON v4 sections, descriptions, confidence and likelihood |
| [task_access.py](skills/ontolink-skills/scripts/task_access.py) | Focused work packet for one task, with SHA and direct-dependency checks |
| [smart_tasks.py](skills/ontolink-skills/scripts/smart_tasks.py) | Deterministic ranked task search in English and Arabic over the canonical graph only |
| [project_setup.py](skills/ontolink-skills/scripts/project_setup.py) | Installer and updater: dry-run, in-place mode, host-file selection, backups, rollback |
| [project_indexer.py](skills/ontolink-skills/scripts/project_indexer.py) | Optional generated code index with file hashes and lightweight symbols |
| [retrieval.py](skills/ontolink-skills/scripts/retrieval.py) | Local BM25 ranking with graph-neighbour signals |
| [context_compiler.py](skills/ontolink-skills/scripts/context_compiler.py) | Adds budgeted retrieval hints and keeps the mediator packet's mandatory fields |
| [project_intelligence.py](skills/ontolink-skills/scripts/project_intelligence.py) | CLI for index, search, focus and enriched context |
| [benchmark_agent_iq.py](skills/ontolink-skills/scripts/benchmark_agent_iq.py) | Synthetic retrieval timing smoke test; despite the name, it does not measure intelligence |
| `test_mediator.py`, `test_improvements.py`, `test_project_intelligence.py`, `test_project_setup.py` | Regression suites: gates, evidence, invalidation, uncertainty, locks, performance, dry runs, setup |

### Distribution scripts (`scripts/`)

| File | Responsibility |
| --- | --- |
| [check.py](scripts/check.py) | Full distribution check: metadata, link resolution, SHACL, example validation, all suites, sitemap, benchmark smoke test |
| [benchmark_storage_formats.py](scripts/benchmark_storage_formats.py) | Reproducible RDF / JSON / Markdown task-access benchmark |
| [generate_sitemap.py](scripts/generate_sitemap.py) | Builds or checks `sitemap.xml` from the public documentation |
| [test_project_rules.py](scripts/test_project_rules.py) | Adapter tests: virtual folders, focused context, revisions, locks, explicit state paths |
| `project_setup.py`, `test_project_setup.py` | Compatibility entry points for the bundled installer and its tests |

### What performs monitoring?

`mediator.py` performs the state inspection: progress, blockers, warnings, current evidence and dependency impact. Its `context` and `validate` commands run these checks when invoked. The adapter orchestrates them, refreshes context after records and on resume, and rebuilds an enabled code index.

The [ontolink-monitoring](skills/ontolink-skills/skills/ontolink-monitoring/SKILL.md) phase defines the agent's monitoring procedure. There is no `monitor.py`, filesystem watcher or always-on service: background monitoring requires separate automation.

## Frequently asked questions

**What happens when an update adds commands to a project that already has data?**
Use the update path that matches your installation method. Updates keep the project graph and the durable files, and the new commands can use that state as long as the format remains compatible. An update is not proof of a migration.

**Does the ontology eliminate hallucinations or prove a product is correct?**
No. The mediator checks structure, local provenance and workflow gates. Agents must inspect the source, the test semantics and the acceptance criteria, and real-world outcomes still need real evidence.

**Does OWL guarantee lower token costs?**
No. The savings come from selective retrieval, compact output and reusing state. Measure your actual usage before reporting savings.

**Can I delete `.ontolink` to clean the project?**
No. `tasks/` is canonical state. Only `index/` (and archives you no longer need) can be rebuilt or removed. Keep secrets out of proof logs.

**A command crashed and now everything says "locked". What do I do?**
Run `.rule/ontolink.py unlock`. It removes only locks whose process has exited, so it never removes a lock held by a live process.

**Does monitoring run continuously?**
No. It runs during active work and on resume.

**Is there a license?**
Not yet. The repository owner still needs to choose and add a `LICENSE` file.

## References and validation

- [Quickstart](skills/ontolink-skills/references/quickstart.md) · [Record contract](skills/ontolink-skills/references/record-contract.md) · [Execution contract](skills/ontolink-skills/references/execution-contract.md)
- [Knowledge model](skills/ontolink-skills/references/knowledge-model.md) · [Lifecycle](skills/ontolink-skills/references/lifecycle.md) · [Uncertainty](skills/ontolink-skills/references/uncertainty.md)
- [Project Intelligence](skills/ontolink-skills/references/project-intelligence.md) · [Validation and limitations](skills/ontolink-skills/references/validation.md) · [Maintenance](skills/ontolink-skills/references/maintenance.md)
- [Standards and attribution](skills/ontolink-skills/assets/sources.json) · [Changelog](CHANGELOG.md)

From the distribution checkout:

```sh
python -m pip install -r requirements-dev.txt   # rdflib + pyshacl for the SHACL check
python scripts/check.py
```

The repository itself contains no generated `.ontolink` directories or project task JSON.

---

## ملخص بالعربية

**OntoLink** حزمة مهارات لوكلاء البرمجة تدير المشروع عبر سبع مراحل متتالية: الاستكشاف، المعمارية، التخطيط، التنفيذ، التحقق، التسليم، المراقبة.

- **التخزين:** حالة المشروع في ملف واحد هو `knowledge.owl` (الحالة والمراحل والاعتماديات)، وتفاصيل كل مهمة في ملف JSON واحد داخل `.ontolink/tasks/`.
- **إغلاق المهام:** لا تُغلق مهمة إلا بدليل نجاح تطابق بصمته SHA-256، وبعد اكتمال المراحل السابقة.
- **الحماية من التعارض:** كل كتابة محمية برقم مراجعة وقفل، فلا يكتب وكيلان فوق بعضهما.

**التثبيت:**

```sh
npx skills add asgmodel/ontolink-skills --skill ontolink-skills
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills --dry-run
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills
```

**الاستخدام اليومي:**

1. `start`: إنشاء الحالة أو استئنافها. أضف `--dry-run` لمعاينة الملفات قبل إنشائها.
2. `search --query`: البحث عن مهمة بالعربية أو الإنجليزية.
3. `context --task`: سياق مختصر للمهمة وحدها (نحو 0.7 KB).
4. `record --expected-revision`: تسجيل التغيير، فتعود حزمة المهمة التالية.

**عند ظهور رسالة «State is locked» بعد تعطل أمر:** نفّذ `unlock`، فهو يحذف فقط الأقفال التي توقفت عملياتها.

**الجديد في 1.5.0:**

- السرعة: التحقق والسياق مع 900 مهمة صارا يستغرقان 0.03 ثانية بدل ~24 ثانية.
- حزمة السياق أصغر بنحو 73% من الإصدار 1.3.
- إخراج JSON مضغوط افتراضياً، و`--pretty` متاح لمن أراد قراءته بنفسه.
- معاينة قبل إنشاء أي ملف.
- إمكانية عدم تعديل `AGENTS.md` أو `CLAUDE.md`.
- دعم التثبيت عبر npx دون نسخة مكررة.
- رسائل أخطاء قصيرة وواضحة.
