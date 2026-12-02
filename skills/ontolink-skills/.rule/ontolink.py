#!/usr/bin/env python3
"""Project-local storage and refresh adapter; never modifies installed skills."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile


def inside(base: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('Use a project-relative path without ..: ' + relative)
    target = base / path
    for candidate in [target, *target.parents]:
        if candidate == base:
            break
        if candidate.is_symlink():
            raise ValueError('Symlink paths are not supported: ' + str(candidate))
    if not target.resolve().is_relative_to(base.resolve()):
        raise ValueError('Path escapes project: ' + relative)
    return target


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.ontolink-', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def run(script: Path, *arguments):
    command = [sys.executable, str(script), *map(str, arguments)]
    result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
    if result.returncode:
        # Report the failing step, not the full command line: payloads can be large.
        step = f'{script.name} {arguments[0]}' if arguments else script.name
        raise ValueError(f'{step} failed ({result.returncode}): {result.stderr.strip()}')
    return json.loads(result.stdout)


class LockedError(FileExistsError):
    """Another adapter session is running, or a crashed one left its lock."""


def lock_owner(lock: Path) -> dict:
    try:
        info = json.loads(lock.read_text(encoding='utf-8'))
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def pid_alive(pid) -> bool | None:
    """True/False on POSIX; None when liveness cannot be checked safely."""
    if not isinstance(pid, int) or pid <= 0 or os.name == 'nt':
        return None  # On Windows, signal 0 is CTRL_C_EVENT: never send it.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextmanager
def session_lock(data: Path):
    lock = inside(data, 'session.lock')
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        info = lock_owner(lock)
        owner = f"pid {info.get('pid')} since {info.get('createdAt')}" if info.get('pid') else 'unknown owner'
        raise LockedError(f'Another OntoLink session is active ({owner}). If none is running, '
                          'release stale locks with the unlock command.') from None
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'pid': os.getpid(), 'host': socket.gethostname(),
                       'createdAt': datetime.now(timezone.utc).isoformat()}, stream)
        yield
    finally:
        lock.unlink(missing_ok=True)


def unlock(state: Path, data: Path, force=False):
    """Remove locks left by crashed processes; never a lock held by a live one."""
    released, kept = [], []
    for lock in (state.with_suffix(state.suffix + '.lock'), data / 'session.lock'):
        if not lock.exists():
            continue
        info = lock_owner(lock)
        same_host = info.get('host') == socket.gethostname()
        alive = pid_alive(info.get('pid')) if same_host else None
        if alive is True:
            kept.append({'lock': lock.name, 'reason': f"pid {info['pid']} is still running"})
        elif alive is False or force:
            lock.unlink(missing_ok=True)
            released.append(lock.name)
        else:
            kept.append({'lock': lock.name, 'reason': 'owner cannot be verified; '
                         'confirm no OntoLink command is running, then use --force'})
    return {'released': released, 'kept': kept}


def refresh(skill: Path, state: Path, data: Path, enable_index=False, focus=None,
            compact=False, packet=None):
    """One verified context rather than running full validation twice."""
    index = inside(data, 'index/project-index.json')
    if enable_index or index.exists():
        run(skill / 'scripts/project_intelligence.py', 'index', '--root', state.parent,
            '--output', index)
    if packet is None:
        command = ['context', '--state', state]
        if focus:
            command += ['--task', focus]
        if focus or compact:
            command += ['--compact']
        packet = run(skill / 'scripts/mediator.py', *command)
    # snapshot verifies graph, task hashes, proof files and project invariants.
    # Scope is constant and documented in SKILL.md; repeating it costs tokens on every call.
    validation = {'status': 'VALID', 'tasks': packet['task_count'],
                  'revision': packet['revision']}
    return {'validation': validation, 'context': packet}

def execute(args):
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Project root must be an existing directory')
    skill = args.skill_root.resolve(strict=True)
    if not (skill / 'scripts/mediator.py').is_file() or not (skill / 'SKILL.md').is_file():
        raise ValueError('Resolve the actual installed ontolink-skills coordinator directory')
    state = inside(root, args.state)
    if args.state != 'knowledge.owl' and not state.is_file():
        raise ValueError('Explicit state must already exist; use the mediator init command deliberately')
    data = inside(state.parent, '.ontolink')
    if args.command == 'start' and getattr(args, 'dry_run', False):
        # Preview before the first write so the user can approve file creation.
        if args.state != 'knowledge.owl':
            return {'state': str(state), 'dry_run': True, 'would_create': []}
        return run(skill / 'scripts/mediator.py', 'bootstrap', '--root', root, '--dry-run')
    if args.command == 'unlock':
        return unlock(state, data, getattr(args, 'force', False))
    data.mkdir(exist_ok=True)
    with session_lock(data):
        if args.command == 'start':
            if args.state == 'knowledge.owl':
                boot = run(skill / 'scripts/mediator.py', 'bootstrap', '--root', root)
                # Bootstrap already validated state and built context: reuse it.
                return {'proposal': boot['proposal'],
                        **refresh(skill, state, data, args.index, packet=boot['context'])}
            return refresh(skill, state, data, args.index)
        if args.command == 'context':
            return refresh(skill, state, data, focus=getattr(args, 'task', None),
                           compact=not getattr(args, 'full', False))
        if args.command == 'focus':
            if not state.is_file():
                raise ValueError('Run start before requesting a task focus')
            command = ['focus', '--state', state, '--task', args.task, '--budget', args.budget]
            if getattr(args, 'strict', False):
                command += ['--strict']
            return run(skill / 'scripts/project_intelligence.py', *command)
        if args.command == 'search':
            if not state.is_file():
                raise ValueError('Run start before searching project tasks')
            limit = getattr(args, 'limit', 5)
            if not 1 <= limit <= 20:
                raise ValueError('Search limit must be between 1 and 20')
            return run(skill / 'scripts/project_intelligence.py', 'search', '--root',
                       state.parent, '--state', state, '--query', args.query,
                       '--limit', limit, '--tasks-only', '--compact')
        if getattr(args, 'json', None) is not None:
            payload = args.json
        else:
            source = inside(state.parent, args.input)
            payload = source.read_text(encoding='utf-8')
        record = json.loads(payload)
        if not isinstance(record, dict):
            raise ValueError('Task record must be a JSON object')
        result = run(skill / 'scripts/mediator.py', 'record', '--state', state,
                     '--json', payload, '--expected-revision', args.expected_revision)
        if getattr(args, 'save_record', False):
            path = inside(data, f'records/revision-{result["revision"]}.json')
            receipt = {
                'formatVersion': 1,
                'operation': 'record',
                'revision': result['revision'],
                'entity': {'id': result['recorded'], 'type': record['type']},
                'recordedAt': datetime.now(timezone.utc).isoformat(),
            }
            if record['type'] == 'Task':
                receipt['taskRecord'] = f'.ontolink/tasks/{result["recorded"]}.json'
            try:
                if path.exists():
                    raise ValueError('Operation record already exists; refusing overwrite')
                atomic_json(path, receipt)
            except (OSError, ValueError) as error:
                raise ValueError(
                    f'Record COMMITTED at revision {result["revision"]}; optional '
                    f'operation record was not saved. Do not resubmit. {error}'
                ) from error
            result['operation_record'] = str(path.relative_to(state.parent))
        try:
            # Compact packet for the next eligible task keeps the write loop cheap.
            return {'record': result, **refresh(skill, state, data, compact=True)}
        except (ValueError, OSError) as error:
            raise ValueError(f'Record COMMITTED at revision {result["revision"]}; refresh failed. '
                             f'Do not resubmit; rerun context. {error}') from error

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ['start', 'context', 'search', 'focus', 'record', 'unlock']:
        child = sub.add_parser(name)
        child.add_argument('--root', type=Path, default=Path.cwd())
        child.add_argument('--skill-root', type=Path, required=True)
        child.add_argument('--state', default='knowledge.owl')
        child.add_argument('--pretty', action='store_true', help='Indented JSON (default: compact)')
        if name == 'start':
            child.add_argument('--index', action='store_true')
            child.add_argument('--dry-run', action='store_true',
                               help='List the files start would create; write nothing')
        if name == 'unlock':
            child.add_argument('--force', action='store_true',
                               help='Also remove locks whose owner cannot be verified')
        if name == 'context':
            child.add_argument('--task', help='Task ID for compact validated context')
            child.add_argument('--full', action='store_true', default=False,
                               help='Full packet with task index (default without --task)')
        if name == 'search':
            child.add_argument('--query', required=True)
            child.add_argument('--limit', type=int, default=5)
        if name == 'focus':
            child.add_argument('--task', required=True)
            child.add_argument('--budget', type=int, default=2000)
            child.add_argument('--strict', action='store_true',
                               help='Full project validation before focused context')
        if name == 'record':
            source = child.add_mutually_exclusive_group(required=True)
            source.add_argument('--input', help='Existing JSON input; not copied into OntoLink')
            source.add_argument('--json', help='Inline JSON; no temporary record file')
            child.add_argument('--expected-revision', type=int, required=True)
            child.add_argument('--save-record', action='store_true',
                               help='Save one optional .ontolink/records/revision-N.json operation record')
    args = parser.parse_args()
    try:
        result = execute(args)
        print(json.dumps(result, ensure_ascii=False, indent=2) if getattr(args, 'pretty', False)
              else json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    except (ValueError, OSError, TypeError) as error:
        parser.exit(2, 'OntoLink project adapter: ' + str(error) + '\n')


if __name__ == '__main__':
    main()
