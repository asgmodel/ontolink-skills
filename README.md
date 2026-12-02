# OntoLink Skills

**One coordinator, one ontology, one JSON record per task.** OntoLink lets coding agents carry a project from discovery to monitoring across sessions. It does not reload every skill or the whole history: a small RDF/XML graph (`knowledge.owl`) holds status, phases and dependencies, and each task's details live in a single JSON file.

> Version **1.5.0**. It merges the `refactor/lean-task-ontology` work with the install, update and FAQ material from `main`, and adds the fixes listed in [CHANGELOG.md](CHANGELOG.md).

## What it does

| Order | Skill | Required outcome |
| --- | --- | --- |
| — | [ontolink-skills](skills/ontolink-skills/SKILL.md) (coordinator) | Canonical state, routing, handoffs |
| 1 | [ontolink-discovery](skills/ontolink-skills/skills/ontolink-discovery/SKILL.md) | Requirements and acceptance criteria |
| 2 | [ontolink-architecture](skills/ontolink-skills/skills/ontolink-architecture/SKILL.md) | Reviewed architecture and contracts |
| 3 | [ontolink-planning](skills/ontolink-skills/skills/ontolink-planning/SKILL.md) | Execution plan and dependencies |
| 4 | [ontolink-implementation](skills/ontolink-skills/skills/ontolink-implementation/SKILL.md) | Working implementation |
| 5 | [ontolink-verification](skills/ontolink-skills/skills/ontolink-verification/SKILL.md) | Current verification evidence |
| 6 | [ontolink-delivery](skills/ontolink-skills/skills/ontolink-delivery/SKILL.md) | Authorized delivery and handoff |
| 7 | [ontolink-monitoring](skills/ontolink-skills/skills/ontolink-monitoring/SKILL.md) | Observed health and follow-up work |

- **Phase order is enforced.** A later phase cannot become READY or DONE while an earlier one is unfinished.
- **DONE requires proof.** Proof means PASS evidence whose proof file and target artifact both match their recorded SHA-256, with no open blockers. Matching hashes show provenance, not correctness, so the agent still reads the proof.
- **Changes propagate.** When an upstream artifact or requirement changes, dependent tasks reopen and dependent artifacts are marked STALE.
- **Writes are guarded.** Every write checks the expected revision and takes a lock, so concurrent agents cannot overwrite each other.
- **Right-sized start.** The first run looks at the source tree and creates 1 (small), 3 (medium) or 7 (large) tasks.

## Install

Requires Python 3.10+ (standard library only) and Node.js 22.20+ if you use npx.

**Option A: Skills CLI (npx).**

```sh
npx skills add asgmodel/ontolink-skills --skill ontolink-skills
# then wire it into the project in place (use the folder the installer chose):
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills --dry-run
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills
```

**Option B: distribution checkout (copies the package into the project).**

```sh
git clone https://github.com/asgmodel/ontolink-skills.git /path/to/ontolink-distribution
python /path/to/ontolink-distribution/skills/ontolink-skills/scripts/project_setup.py \
  --project /path/to/app --skills-dir .agents/skills
```

Installing never runs project code. Setup:

- copies `.rule/` (policy and adapter) into the project;
- adds a short managed block to `AGENTS.md`, and to `GEMINI.md` / `CLAUDE.md` only if those files already exist (`--host-files none` skips all of them);
- backs up anything it replaces under `.ontolink/archive/`, and rolls back if it fails;
- creates or reuses `knowledge.owl`.

`--dry-run` lists everything it would write and changes nothing.

## Everyday use

```sh
S=.agents/skills/ontolink-skills          # or .claude/skills/ontolink-skills
python .rule/ontolink.py start   --root . --skill-root $S --dry-run   # preview first run
python .rule/ontolink.py start   --root . --skill-root $S
python .rule/ontolink.py search  --root . --skill-root $S --query "SQL login"
python .rule/ontolink.py context --root . --skill-root $S --task task-build
python .rule/ontolink.py record  --root . --skill-root $S \
  --json '{"id":"task-build","type":"Task","lastUpdate":"Login endpoint implemented"}' --expected-revision 3
```

- `search` returns only id/title/status/phase. `context --task` returns a compact packet: the task, direct dependencies, gates, blockers and evidence.
- `context` without `--task` returns a compact packet for the next eligible task. Add `--full` for the task index.
- `record` commits one change and returns a compact packet for what comes next.
- All output is single-line JSON. Add `--pretty` when a person will read it.
- Pass `--state path.owl` on every command if the project uses a non-default state file.

### Project layout

```text
app/
  knowledge.owl              # project, task summaries, unique links, task-JSON hashes
  .rule/ONTOLOGY-FIRST.md    # policy read by agents
  .rule/ontolink.py          # adapter (start/search/context/record/unlock)
  .ontolink/tasks/<id>.json  # one current, complete record per task
```

`records/`, `proofs/`, `archive/` and `events/` under `.ontolink/` appear only when real content needs them. The optional code index lives in `.ontolink/index/` and can be rebuilt.

### Task JSON v4

A task file contains `properties`, one `relationships` map (no duplicated `dependsOn`), and an optional deep `description` (`context`, `problem`, `objective`, `scope`, `approach`, `acceptanceCriteria`, `constraints`, `notes`).

It also has optional sections: files, proofs, evidence, blockers, warnings, risks, decisions, requirements, testResults, steps, reports, communication, `confidence` and `likelihood`. Empty sections are left out.

See the [record contract](skills/ontolink-skills/references/record-contract.md) and the [template](skills/ontolink-skills/assets/task-template.json).

## Mediator commands

`skills/ontolink-skills/scripts/mediator.py` is the engine. The adapter calls it for you.

| Command | Purpose |
| --- | --- |
| `bootstrap [--root] [--dry-run]` | Create or validate and reuse `<root>/knowledge.owl` |
| `init --project --title --output [--scale]` | Deliberately create a new, named state; refuses to overwrite |
| `context --state [--task] [--compact] [--budget]` | Validated packet; the budget is a bytes/3 estimate, not billed tokens |
| `record --state (--json \| --input) --expected-revision N` | Upsert one record under the revision guard and lock |
| `validate --state` | Structure, provenance and workflow checks; read-only |

`--ontology` and `--pretty` are global options and go before the command.

## Troubleshooting

| Message | What to do |
| --- | --- |
| `Revision conflict` | Run `context` again, reconcile, then retry with the new revision |
| `State is locked by another OntoLink writer (pid …)` | Wait. If nothing is running, run `ontolink.py unlock`: it removes only locks whose process is dead. Use `--force` for locks whose owner cannot be verified (other host, Windows) |
| `Record COMMITTED … refresh failed` | The write succeeded. Run `context`; do not resubmit |
| `Task JSON missing or changed` | Someone edited `.ontolink/tasks/*.json` by hand. Restore it from git; never delete state |
| `Earlier phase is incomplete` | Finish the earlier phase's task first; this guard is intended |

## Update without losing data

- **npx installs:** `npx skills update ontolink-skills --project`, then rerun `project_setup.py` with the same `--skills-dir`.
- **Copied installs:** `git -C /path/to/ontolink-distribution pull --ff-only`, then rerun `project_setup.py`.

Setup validates the existing graph with the incoming mediator before replacing anything. It also checks that the graph bytes did not change, and keeps backups. Older graphs (v2/v3 task JSON, legacy Event nodes) stay readable and are migrated as tasks change.

## Performance and tokens

Measured on this release in a 40-file sample project:

| | `main` 1.3.0 | lean branch 1.4.0 | **1.5.0** |
| --- | ---: | ---: | ---: |
| Instructions an agent loads (coordinator + policy + one phase) | 18.5 KB | 7.4 KB | **7.0 KB** |
| `context` packet | 2.6 KB | 2.1 KB | **0.7 KB** |
| `validate` + `context` with 900 tasks | — | ~24 s | **0.03 s** |

Byte counts are not provider token counts, so measure your own usage before quoting savings. The lean branch includes a reproducible [storage-format benchmark](scripts/benchmark_storage_formats.py) (RDF vs JSON vs Markdown):

```sh
python scripts/benchmark_storage_formats.py --out /tmp/ontolink-benchmark --repeats 100
```

## FAQ

**Does the ontology stop hallucinations or prove the product works?** No. It checks structure, provenance and workflow gates. Agents must still read source, run tests and check acceptance criteria.

**Is OWL cheaper than Markdown?** Not by itself. The savings come from selective retrieval: one task at a time, compact output. In the bundled benchmark, Markdown was the smallest format.

**Can I delete `.ontolink`?** No. `tasks/` is canonical. Only `index/` (and archives you no longer need) can be removed.

**Does monitoring run in the background?** No. Checks run when a command runs, and background monitoring needs separate automation.

**Is it a full OWL reasoner?** No. It is a constrained, named-node RDF/XML store, and unsupported constructs fail explicitly.

## Development

```sh
python -m pip install -r requirements-dev.txt   # rdflib + pyshacl for the SHACL check
python scripts/check.py                         # metadata, SHACL, all regression suites, sitemap
```

The repository itself contains no generated `.ontolink` directories or project task JSON.

---

## بالعربية (ملخص سريع)

OntoLink يدير المشروع عبر سبع مراحل متتالية: الاستكشاف، المعمارية، التخطيط، التنفيذ، التحقق، التسليم، المراقبة.

- **التخزين:** حالة المشروع في ملف واحد هو `knowledge.owl`، وتفاصيل كل مهمة في ملف JSON واحد خاص بها.
- **إغلاق المهام:** لا تُغلق مهمة إلا بدليل نجاح مطابق للبصمة.
- **الحماية من التعارض:** كل كتابة محمية برقم مراجعة وقفل.

**التثبيت:**

```sh
npx skills add asgmodel/ontolink-skills --skill ontolink-skills
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills --dry-run
python .claude/skills/ontolink-skills/scripts/project_setup.py --project . --skills-dir .claude/skills
```

**الاستخدام اليومي:** أولاً `start` (مع `--dry-run` لمعاينة الملفات قبل إنشائها). ثم `search` للبحث عن مهمة، فـ`context --task` لسياق مختصر، ثم `record` لتسجيل التغيير.

**عند ظهور رسالة «State is locked» بعد تعطل:** نفّذ `unlock`. هذا الأمر لا يحذف قفلاً تملكه عملية ما زالت تعمل.

**الجديد في 1.5.0:**

- السرعة: كل أمر صار يستغرق أجزاء من الثانية بدل ~24 ثانية مع 900 مهمة.
- حزمة السياق أصغر بنحو 73% مقارنة بـ main.
- معاينة قبل إنشاء أي ملف.
- إمكانية عدم تعديل `AGENTS.md`/`CLAUDE.md`.
- دعم التثبيت عبر npx دون نسخة مكررة.
- رسائل أخطاء واضحة بدل Traceback.
