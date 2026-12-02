"""Regression tests for the 1.5.0 improvements: speed, locks, previews, compact output."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from mediator import LockedError, acquire_lock, bootstrap, initialize, snapshot, validate, ONTOLOGY
from rdf_store import Store, O, TYPE

SKILL = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


adapter = load('ontolink_adapter_improvements', SKILL / '.rule/ontolink.py')
manager = load('ontolink_setup_improvements', SKILL / 'scripts/project_setup.py')


def chain_graph(count):
    graph = Store(); p = O + 'project:perf'
    graph.add(p, TYPE, O + 'Project', True); graph.add(p, O + 'title', 'Perf'); graph.add(p, O + 'revision', 0)
    for i in range(count):
        task = p + f'/task-{i}'
        graph.add(task, TYPE, O + 'Task', True); graph.add(task, O + 'phase', O + 'build', True)
        graph.add(task, O + 'belongsTo', p, True); graph.add(task, O + 'title', f'Task {i}')
        graph.add(task, O + 'owner', 'me'); graph.add(task, O + 'requiredKind', 'implementation')
        graph.add(task, O + 'status', 'TODO')
        if i:
            graph.add(task, O + 'dependsOn', p + f'/task-{i - 1}', True)
    return graph


class StoreIndexTests(unittest.TestCase):
    def test_indexes_follow_add_set_remove_and_reassignment(self):
        g = Store()
        g.add('urn:a', O + 'x', '1'); g.add('urn:a', O + 'x', '2'); g.add('urn:b', O + 'dependsOn', 'urn:a', True)
        self.assertEqual(g.values('urn:a', O + 'x'), ['1', '2'])
        self.assertEqual(g.referrers(O + 'dependsOn', 'urn:a'), {'urn:b'})
        g.set('urn:a', O + 'x', '3')
        self.assertEqual(g.values('urn:a', O + 'x'), ['3'])
        g.triples = {t for t in g.triples if t[0] != 'urn:b'}
        self.assertEqual(g.referrers(O + 'dependsOn', 'urn:a'), set())
        self.assertEqual(g.subjects(), {'urn:a'})
        clone = copy.deepcopy(g); clone.set('urn:a', O + 'x', '4')
        self.assertEqual(g.one('urn:a', O + 'x'), '3')
        self.assertEqual(clone.one('urn:a', O + 'x'), '4')

    def test_large_chain_validates_quickly_and_cycles_are_found(self):
        graph = chain_graph(3000)
        ontology = Store.read(ONTOLOGY)
        with tempfile.TemporaryDirectory() as temp:
            started = time.perf_counter()
            validate(graph, Path(temp), ontology)
            snapshot(graph, ontology, Path(temp))
            self.assertLess(time.perf_counter() - started, 5)
            p = O + 'project:perf'
            graph.add(p + '/task-0', O + 'dependsOn', p + '/task-2999', True)
            with self.assertRaisesRegex(ValueError, 'Dependency cycle'):
                validate(graph, Path(temp), ontology)


class LockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_lock_records_owner_and_explains_recovery(self):
        lock = self.root / 'knowledge.owl.lock'
        acquire_lock(lock)
        self.assertEqual(json.loads(lock.read_text())['pid'], os.getpid())
        with self.assertRaises(LockedError) as caught:
            acquire_lock(lock)
        self.assertIsInstance(caught.exception, FileExistsError)
        self.assertIn('unlock', str(caught.exception))

    def test_unlock_releases_dead_owner_but_keeps_live_and_unknown(self):
        state = self.root / 'knowledge.owl'; data = self.root / '.ontolink'; data.mkdir()
        dead = subprocess.Popen([sys.executable, '-c', 'pass']); dead.wait()
        state_lock = state.with_suffix('.owl.lock')
        state_lock.write_text(json.dumps({'pid': dead.pid, 'host': adapter.socket.gethostname()}))
        (data / 'session.lock').write_text(json.dumps({'pid': os.getpid(), 'host': adapter.socket.gethostname()}))
        result = adapter.unlock(state, data)
        if os.name != 'nt':
            self.assertEqual(result['released'], ['knowledge.owl.lock'])
            self.assertFalse(state_lock.exists())
        self.assertTrue((data / 'session.lock').exists())
        (data / 'session.lock').write_text('not json')
        self.assertTrue(adapter.unlock(state, data)['kept'])
        self.assertEqual(adapter.unlock(state, data, force=True)['released'], ['session.lock'])


class PreviewAndOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'app'; self.root.mkdir()

    def adapter_run(self, command='start', **options):
        args = dict(root=self.root, skill_root=SKILL, state='knowledge.owl', command=command,
                    index=False, input=None, json=None)
        args.update(options)
        return adapter.execute(argparse.Namespace(**args))

    def test_dry_runs_write_nothing(self):
        preview = bootstrap(self.root, Store.read(ONTOLOGY), dry_run=True)
        self.assertIn('knowledge.owl', preview['would_create'])
        self.assertEqual(self.adapter_run(dry_run=True)['would_create'], preview['would_create'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cli_output_is_compact_unless_pretty(self):
        self.adapter_run()
        mediator = str(SKILL / 'scripts/mediator.py'); state = str(self.root / 'knowledge.owl')
        compact = subprocess.run([sys.executable, mediator, 'context', '--state', state],
                                 capture_output=True, text=True, check=True).stdout
        pretty = subprocess.run([sys.executable, mediator, '--pretty', 'context', '--state', state],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(compact), json.loads(pretty))
        self.assertEqual(compact.count('\n'), 1)
        self.assertLess(len(compact), len(pretty))

    def test_intelligence_errors_are_short_messages(self):
        result = subprocess.run([sys.executable, str(SKILL / 'scripts/project_intelligence.py'), 'focus',
                                 '--state', str(self.root / 'missing.owl'), '--task', 'task-x'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)

    def test_record_refresh_returns_compact_packet(self):
        self.adapter_run()
        result = self.adapter_run('record', json=json.dumps(
            {'id': 'task-discover', 'type': 'Task', 'lastUpdate': 'Reviewed sources'}), expected_revision=0)
        self.assertEqual(result['context']['revision'], 1)
        self.assertNotIn('task_index', result['context'])


class SetupOptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=SKILL.parent); self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / 'application'; self.project.mkdir()

    def test_dry_run_and_host_file_defaults(self):
        (self.project / 'CLAUDE.md').write_text('# Team rules\n')
        plan = manager.setup(self.project, dry_run=True)
        self.assertEqual(plan['hostFiles'], ['AGENTS.md', 'CLAUDE.md'])
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), ['CLAUDE.md'])
        result = manager.setup(self.project)
        self.assertFalse((self.project / 'GEMINI.md').exists())
        claude = (self.project / 'CLAUDE.md').read_text()
        self.assertIn('# Team rules', claude)
        self.assertIn('--skill-root .agents/skills/ontolink-skills', claude)
        self.assertEqual(result['hostFiles'], ['AGENTS.md', 'CLAUDE.md'])

    def test_host_files_none_leaves_instructions_untouched(self):
        manager.setup(self.project, host_files='none')
        self.assertFalse((self.project / 'AGENTS.md').exists())
        with self.assertRaisesRegex(ValueError, 'Unsupported host'):
            manager.setup(self.project, host_files='README.md', dry_run=True)

    def test_in_place_setup_for_skills_cli_install(self):
        installed = self.project / '.claude/skills/ontolink-skills'
        installed.parent.mkdir(parents=True)
        import shutil
        shutil.copytree(SKILL, installed, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        result = manager.setup(self.project, skills_dir='.claude/skills', source=installed, host_files='none')
        self.assertTrue(result['inPlace'])
        self.assertTrue((installed / 'SKILL.md').is_file())
        self.assertTrue((self.project / 'knowledge.owl').is_file())
        self.assertEqual(json.loads((self.project / '.ontolink/tasks/task-discover.json').read_text())['id'],
                         'task-discover')


if __name__ == '__main__':
    unittest.main()
