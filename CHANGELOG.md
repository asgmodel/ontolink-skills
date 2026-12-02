# Changelog

## 1.5.0

Built on `refactor/lean-task-ontology-20261123` (e3ffbb5), with the install, update and FAQ guidance from `main` (eaa38c9) restored.

### Performance
- **Indexed RDF store.** `rdf_store.Store` keeps (subject, predicate), (predicate, object) and per-subject indexes, so lookups no longer scan every triple. With 900 tasks, `validate` + `context` dropped from ~24 s to ~0.03 s, and 3000 tasks finish in well under a second. The public API is unchanged, and assigning `store.triples` rebuilds the indexes.
- **Linear algorithms.** Dependency reachability uses the reverse index. Phase-order checks in `validate` and `reconcile` are computed once instead of once per task. The cycle check is iterative and cannot hit Python's recursion limit. `phases()` results are cached per ontology revision.

### Tokens
- All agent-facing commands (mediator, adapter, project intelligence) print compact single-line JSON. Add `--pretty` for indented output.
- The adapter's `context` without `--task`, and the packet returned after `record`, are now compact packets for the next eligible task. Use `context --full` for the previous full packet with the task index.
- `start` reuses the context that bootstrap already validated instead of computing it twice.
- Adapter errors name the failing step instead of echoing the whole command line and JSON payload. The validation block no longer repeats a constant 130-byte disclaimer on every call.
- Result in a 40-file sample project: the `context` packet is 0.7 KB, down from 2.6 KB on `main` and 2.1 KB on the lean branch.
- The coordinator `SKILL.md` and `ONTOLOGY-FIRST.md` were rewritten to be shorter (6.1 KB together, down from 16.4 KB on `main`), with a troubleshooting section.
- The project size check and the code index ignore agent tooling folders (`.agents`, `.claude`, `.codex`, `.gemini`, `.cursor`, `.windsurf`, `.rule`), so installed skills no longer inflate the task count or pollute search results.

### Reliability and safety
- **Owned locks.** Each lock records pid, host and time, and a busy lock now gives a readable message instead of `[Errno 17] File exists`. The new `ontolink.py unlock` removes only locks whose process has exited. `--force` is required when the owner cannot be checked (another host, or Windows, where signal 0 would send Ctrl+C).
- **Preview before writing.** `mediator.py bootstrap --dry-run`, `ontolink.py start --dry-run` and `project_setup.py --dry-run` list the files they would create and write nothing.
- **Host instruction files.** Setup always updates `AGENTS.md`, but updates `GEMINI.md` and `CLAUDE.md` only if they already exist. `--host-files AGENTS.md,CLAUDE.md` chooses the files explicitly, and `--host-files none` touches none of them. The managed block now contains the exact `start` command.
- **npx installs work in place.** When `--skills-dir` points at the folder the Skills CLI installed into, setup wires that package up instead of failing with "must not overwrite its source package" or creating a second copy.
- `project_intelligence.py` reports errors as one short line instead of a Python traceback.

### Tests
- New `test_improvements.py` (11 tests): index consistency and deepcopy, a 3000-task chain with cycle detection, lock ownership and `unlock`, dry runs, compact output, intelligence errors, compact record refresh, host-file defaults and `none`, and in-place setup.
- All 72 existing tests still pass (one adapter test now asks for `--full` explicitly).

### Not changed
- The OWL vocabulary, SHACL shapes, task JSON v4 format and on-disk layout are the same, so existing projects need no migration.
- The repository still has no LICENSE file. The owner needs to choose one.
