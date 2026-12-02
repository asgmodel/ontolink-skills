#!/usr/bin/env python3
"""OWL-mediated project state, compact context and guarded local updates."""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import socket
import tempfile
from datetime import datetime, timezone
from xml.etree.ElementTree import ParseError
from rdf_store import Store, O, TYPE
from task_contract import FORMAT_VERSION, TASK_DETAILS, LIST_SECTIONS, validate_sections

ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY = ROOT / 'assets' / 'ontolink.owl'
STATUSES = {'TODO', 'READY', 'RUNNING', 'BLOCKED', 'DONE'}
TYPES = {'Task', 'Artifact', 'Evidence', 'Requirement', 'Contract', 'Decision', 'Recommendation', 'Warning', 'Blocker', 'Risk', 'Actor', 'Message', 'ConfidenceAssessment', 'LikelihoodAssessment', 'Event'}
RESOURCES = {'dependsOn', 'usesArtifact', 'affects', 'supports', 'assesses', 'derivedFrom', 'satisfies', 'source', 'target'}
LISTS = RESOURCES | {'requiredKind'}
LITERALS = {'title', 'owner', 'role', 'status', 'kind', 'path', 'contentHash', 'proofPath', 'proofHash', 'targetHash', 'outcome', 'summary', 'severity', 'rationale', 'method', 'value', 'calibrated', 'eventScope', 'timeHorizon', 'messageStatus', 'externalReference', 'weight', 'createdAt', 'blocking', 'action', 'basis'}
HASH = re.compile(r'^[a-f0-9]{64}$')


class LockedError(FileExistsError):
    """Another writer holds the state lock (or a crashed writer left it behind)."""


def lock_owner(lock):
    try:
        info = json.loads(Path(lock).read_text(encoding='utf-8'))
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def acquire_lock(lock):
    """Create ``lock`` exclusively and record who owns it."""
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        info = lock_owner(lock)
        owner = (f"pid {info.get('pid')} on {info.get('host')} since {info.get('createdAt')}"
                 if info.get('pid') else 'unknown owner')
        raise LockedError(f'State is locked by another OntoLink writer ({owner}): {lock}. '
                          'Wait for it to finish. If no OntoLink command is running, '
                          'release it with: .rule/ontolink.py unlock') from None
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump({'pid': os.getpid(), 'host': socket.gethostname(), 'createdAt': stamp()}, stream)


def dumps(data, pretty=False):
    """Compact JSON by default: agents pay for every whitespace byte."""
    if pretty:
        return json.dumps(data, ensure_ascii=False, indent=2)
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def local_path(root, value):
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError('Evidence/artifact paths must be relative to the project state directory')
    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f'Missing or out-of-scope file: {value}')
    return path


def phases(ontology):
    cached = getattr(ontology, '_ontolink_phases', None)
    if cached is not None and cached[0] == ontology.version:
        return [dict(item) for item in cached[1]]
    result = _phases(ontology)
    ontology._ontolink_phases = (ontology.version, [dict(item) for item in result])
    return result


def _phases(ontology):
    result = []
    for node in ontology.typed('Phase'):
        route = ontology.one(node, O + 'routesTo')
        if not route or not ontology.has_type(route, 'Skill'):
            raise ValueError('Phase routesTo must reference a Skill individual')
        result.append({'id': node, 'order': int(ontology.one(node, O + 'order')), 'skill': ontology.one(route, O + 'skillName'), 'required_kind': ontology.one(node, O + 'requiredKind'), 'engineering': sorted(ontology.one(s, O + 'skillName') for s in ontology.values(node, O + 'usesSkill')), 'next': ontology.one(node, O + 'nextPhase')})
    result.sort(key=lambda x: x['order'])
    if not result or len({p['order'] for p in result}) != len(result):
        raise ValueError('Ontology needs unique, ordered phases')
    if any(not p['skill'] or not p['required_kind'] for p in result):
        raise ValueError('Every phase needs a skill and an outcome artifact kind')
    for index, phase in enumerate(result):
        expected = result[index + 1]['id'] if index + 1 < len(result) else None
        if phase['next'] != expected:
            raise ValueError('OWL nextPhase relations disagree with the ordered phase sequence')
    return result


def project(graph):
    nodes = graph.typed('Project')
    if len(nodes) != 1:
        raise ValueError('State must contain exactly one Project')
    return nodes[0]


def identifier(graph, short):
    if not isinstance(short, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', short):
        raise ValueError('Node IDs use lowercase letters, numbers and hyphens')
    return project(graph) + '/' + short


def short(node):
    return node.rsplit('/', 1)[-1]


def evidence_valid(graph, evidence, root):
    if graph.one(evidence, O + 'outcome') != 'PASS':
        return False
    artifact = graph.one(evidence, O + 'supports')
    if not artifact or not graph.has_type(artifact, 'Artifact') or graph.one(artifact, O + 'status') != 'CURRENT':
        return False
    try:
        return (graph.one(evidence, O + 'targetHash') == graph.one(artifact, O + 'contentHash') == sha(local_path(root, graph.one(artifact, O + 'path')))
                and graph.one(evidence, O + 'proofHash') == sha(local_path(root, graph.one(evidence, O + 'proofPath'))))
    except (ValueError, OSError, TypeError):
        return False


LINKS = (O + 'dependsOn', O + 'usesArtifact', O + 'derivedFrom')


def reachable(graph, seeds):
    """Seeds plus every node that depends on them, directly or transitively."""
    found, pending = set(seeds), list(seeds)
    while pending:
        node = pending.pop()
        for predicate in LINKS:
            for subject in graph.referrers(predicate, node):
                if subject not in found:
                    found.add(subject)
                    pending.append(subject)
    return found


def active_blocks(graph, task):
    nodes = []
    scope = {task} | set(graph.values(task, O + 'usesArtifact')) | {project(graph)}
    for node in graph.typed('Blocker') + graph.typed('Warning'):
        blocking = graph.has_type(node, 'Blocker') or graph.one(node, O + 'severity') == 'CRITICAL' or graph.one(node, O + 'blocking') == 'true'
        if graph.one(node, O + 'status') == 'OPEN' and blocking and scope & set(graph.values(node, O + 'affects')):
            nodes.append(node)
    return sorted(nodes)


def task_gate(graph, task, root):
    errors = []
    for dep in graph.values(task, O + 'dependsOn'):
        if graph.has_type(dep, 'Task') and graph.one(dep, O + 'status') != 'DONE':
            errors.append('dependency:' + short(dep))
        if graph.has_type(dep, 'Artifact') and graph.one(dep, O + 'status') != 'CURRENT':
            errors.append('stale-artifact:' + short(dep))
    errors += ['blocker:' + short(x) for x in active_blocks(graph, task)]
    artifacts = [a for a in graph.typed('Artifact') if a in graph.values(task, O + 'usesArtifact') and graph.one(a, O + 'status') == 'CURRENT']
    for kind in graph.values(task, O + 'requiredKind'):
        matching = [a for a in artifacts if graph.one(a, O + 'kind') == kind]
        if not any(evidence_valid(graph, e, root) for e in graph.typed('Evidence') if graph.one(e, O + 'supports') in matching):
            errors.append('missing-current-evidence:' + kind)
    return errors


# Task detail lives in one file; the graph stores a small routing projection.
TASK_LIMIT = 8


def task_document(graph, node, revision, previous=None, detail=None):
    """Build one compact JSON record with each relationship represented once."""
    properties, relationships = {}, {}
    for subject, predicate, value, resource in sorted(graph.about(node)):
        if predicate == TYPE:
            continue
        key = predicate.removeprefix(O)
        if key in {'taskRecord', 'taskRecordHash', 'updatedAt', 'createdAt'}:
            continue
        if resource and key != 'phase':
            relationships.setdefault(key, []).append(value)
        else:
            properties.setdefault(key, []).append(value)
    properties = {key: (values[0] if len(values) == 1 else values)
                  for key, values in sorted(properties.items())}
    relationships = {key: sorted(set(values))
                     for key, values in sorted(relationships.items())}
    payload = {'formatVersion': FORMAT_VERSION, 'id': short(node), 'type': 'Task',
               'uri': node, 'revision': revision, 'updatedAt': stamp(),
               'properties': properties, 'relationships': relationships}
    for key in sorted(TASK_DETAILS):
        value = (detail or {}).get(key, (previous or {}).get(key))
        if value is None or value == [] or value == {} or value == '':
            continue
        if key in LIST_SECTIONS:
            if not isinstance(value, list):
                raise ValueError('Task detail must be an array: ' + key)
            unique = {}
            for item in value:
                token = json.dumps(item, sort_keys=True, ensure_ascii=False)
                unique[token] = item
            value = list(unique.values())
        payload[key] = value
    validate_sections(payload)
    return payload


def task_path(root, node):
    name = short(node)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', name):
        raise ValueError('Invalid task record ID')
    folder = root / '.ontolink' / 'tasks'
    target = folder / (name + '.json')
    if folder.is_symlink() or target.is_symlink():
        raise ValueError('Task record symlinks are unsupported')
    return target


def save_task_document(graph, node, root, revision, detail=None):
    path = task_path(root, node)
    old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    if old is not None and (old.get('id') != short(node) or old.get('type') != 'Task'):
        raise ValueError('Existing task JSON identity conflicts with graph')
    document = task_document(graph, node, revision, old, detail)
    content = (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.task-', suffix='.json', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    graph.set(node, O + 'taskRecord', '.ontolink/tasks/' + short(node) + '.json')
    graph.set(node, O + 'taskRecordHash', hashlib.sha256(content).hexdigest())
    # updatedAt is stored in the task JSON; do not duplicate it in the graph.
    graph.remove(node, O + 'updatedAt')


def project_scale(root):
    """Choose task scaffolding from the real source footprint."""
    # Agent/tooling folders (installed skills, rules) are not application source.
    excluded = {'.git', '.ontolink', '.agents', '.claude', '.codex', '.gemini', '.cursor',
                '.windsurf', '.rule', 'node_modules', '.venv', 'venv', '__pycache__',
                'dist', 'build', 'bin', 'obj'}
    count = 0
    for path in root.rglob('*'):
        if set(path.relative_to(root).parts) & excluded or not path.is_file():
            continue
        count += 1
        if count > 200:
            break
    scale = 'small' if count <= 25 else 'medium' if count <= 200 else 'large'
    return {'scale': scale, 'sourceFilesInspected': count,
            'strategy': '1 starter task' if scale == 'small' else
                        '3 starter tasks' if scale == 'medium' else '7 phase tasks'}


def validate(graph, root, ontology, check_task_records=True):
    p = project(graph)
    revision = int(graph.one(p, O + 'revision'))
    if revision < 0:
        raise ValueError('Project revision must be non-negative')
    known = graph.subjects() | ontology.subjects()
    allowed_types = TYPES | {'Project'}
    for s in graph.subjects():
        kinds = graph.values(s, TYPE)
        if len(kinds) != 1 or kinds[0].removeprefix(O) not in allowed_types:
            raise ValueError('Each state node needs one supported class: ' + s)
        if s != p and (not s.startswith(p + '/') or graph.one(s, O + 'belongsTo') != p):
            raise ValueError('State node must belong to this project: ' + s)
    for s, pred, value, resource in graph.triples:
        if resource and value not in known:
            raise ValueError('Dangling relationship: ' + value)
        if pred != TYPE and not pred.startswith(O):
            raise ValueError('Unsupported state predicate')
    phase_map = {item['id']: item for item in phases(ontology)}
    phase_ids = set(phase_map)
    # Lowest phase order that still has an unfinished task (computed once, not per task).
    open_orders = [phase_map[graph.one(t, O + 'phase')]['order'] for t in graph.typed('Task')
                   if graph.one(t, O + 'phase') in phase_map and graph.one(t, O + 'status') != 'DONE']
    first_open = min(open_orders, default=None)
    for task in graph.typed('Task'):
        record = graph.one(task, O + 'taskRecord')
        if check_task_records and record is not None:
            expected = '.ontolink/tasks/' + short(task) + '.json'
            if record != expected or not HASH.fullmatch(graph.one(task, O + 'taskRecordHash', '')):
                raise ValueError('Task JSON reference or hash is invalid')
            path = task_path(root, task)
            if not path.is_file() or sha(path) != graph.one(task, O + 'taskRecordHash'):
                raise ValueError('Task JSON missing or changed: ' + short(task))
            document = json.loads(path.read_text(encoding='utf-8'))
            if document.get('id') != short(task) or document.get('uri') != task:
                raise ValueError('Task JSON identity mismatch')
            relations = document.get('relationships', {})
            props = document.get('properties', {})
            legacy_v2 = document.get('formatVersion') == 2
            if set(relations) & set(props) and not legacy_v2:
                raise ValueError('Duplicate task relations across JSON sections')
            validate_sections(document)
            for key, values in relations.items():
                if not isinstance(values, list) or len(values) != len(set(values)):
                    raise ValueError('Repeated task relation: ' + key)
                if sorted(values) != sorted(graph.values(task, O + key)):
                    raise ValueError('Task JSON graph relation mismatch: ' + key)
            for key in ('status', 'title', 'phase', 'owner'):
                actual = graph.one(task, O + key)
                if key in props and props[key] != actual:
                    if not (legacy_v2 and props[key] == [actual]):
                        raise ValueError('Task JSON graph property mismatch: ' + key)
        if graph.one(task, O + 'status') not in STATUSES or graph.one(task, O + 'phase') not in phase_ids:
            raise ValueError('Invalid task status or phase')
        if not graph.one(task, O + 'owner') or not graph.one(task, O + 'title') or not graph.values(task, O + 'requiredKind'):
            raise ValueError('Task needs an owner, title and acceptance artifact kind')
        phase = graph.one(task, O + 'phase')
        if phase_map[phase]['required_kind'] not in graph.values(task, O + 'requiredKind'):
            raise ValueError('Task cannot remove the ontology-required outcome kind')
        if graph.one(task, O + 'status') in {'READY', 'RUNNING', 'DONE'}:
            if first_open is not None and first_open < phase_map[phase]['order']:
                earlier = next(item['id'] for item in phases(ontology) if item['order'] == first_open)
                raise ValueError('Earlier phase is incomplete: ' + earlier)
        weight = float(graph.one(task, O + 'weight', '1'))
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError('Task weight must be finite and positive')
        if graph.one(task, O + 'status') == 'DONE' and task_gate(graph, task, root):
            raise ValueError('DONE task lacks current evidence or has unmet dependencies/blockers: ' + short(task))
    # Iterative depth-first search: long dependency chains cannot hit Python's recursion limit.
    visited, pending = set(), set()
    for start in sorted(graph.subjects()):
        if start in visited:
            continue
        stack = [(start, iter(graph.values(start, O + 'dependsOn') + graph.values(start, O + 'derivedFrom')))]
        pending.add(start)
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop(); pending.discard(node); visited.add(node)
            elif child in pending:
                raise ValueError('Dependency cycle at ' + short(child))
            elif child not in visited:
                pending.add(child)
                stack.append((child, iter(graph.values(child, O + 'dependsOn') + graph.values(child, O + 'derivedFrom'))))
    for artifact in graph.typed('Artifact'):
        if graph.one(artifact, O + 'status') not in {'CURRENT', 'STALE'}:
            raise ValueError('Artifact status must be CURRENT or STALE')
        if not graph.one(artifact, O + 'kind') or not HASH.fullmatch(graph.one(artifact, O + 'contentHash', '')):
            raise ValueError('Artifact needs a kind and SHA-256')
        if graph.one(artifact, O + 'status') == 'CURRENT' and sha(local_path(root, graph.one(artifact, O + 'path'))) != graph.one(artifact, O + 'contentHash'):
            raise ValueError('Artifact bytes changed; record the new revision and invalidate dependents')
    for evidence in graph.typed('Evidence'):
        if graph.one(evidence, O + 'outcome') not in {'PASS', 'FAIL', 'BLOCKED'} or not graph.has_type(graph.one(evidence, O + 'supports'), 'Artifact'):
            raise ValueError('Evidence needs an artifact and PASS/FAIL/BLOCKED outcome')
        if not all(HASH.fullmatch(graph.one(evidence, O + prop, '')) for prop in ['targetHash', 'proofHash']):
            raise ValueError('Evidence needs target and proof hashes')
        if sha(local_path(root, graph.one(evidence, O + 'proofPath'))) != graph.one(evidence, O + 'proofHash'):
            raise ValueError('Evidence proof bytes changed')
    for kind in ['ConfidenceAssessment', 'LikelihoodAssessment']:
        for node in graph.typed(kind):
            if not graph.one(node, O + 'assesses') or not graph.one(node, O + 'method') or not graph.one(node, O + 'rationale'):
                raise ValueError('Assessment needs target, method and rationale')
            value = graph.one(node, O + 'value')
            if value is not None and (not math.isfinite(float(value)) or not 0 <= float(value) <= 1):
                raise ValueError('Assessment value must be finite and in [0,1]; omit it when unknown')
            if graph.one(node, O + 'calibrated') not in {'true', 'false'}:
                raise ValueError('Assessment must declare whether it is calibrated')
            if kind == 'LikelihoodAssessment' and (not graph.one(node, O + 'eventScope') or not graph.one(node, O + 'timeHorizon')):
                raise ValueError('Likelihood needs a named event and time horizon')
    for kind in ['Warning', 'Blocker']:
        for node in graph.typed(kind):
            if graph.one(node, O + 'status') not in {'OPEN', 'CLOSED'} or not graph.values(node, O + 'affects') or not graph.one(node, O + 'summary'):
                raise ValueError('Signal needs OPEN/CLOSED, affected nodes and a summary')
            if kind == 'Warning' and graph.one(node, O + 'severity') not in {'INFO', 'WARNING', 'CRITICAL'}:
                raise ValueError('Warning needs an explicit severity')
    for message in graph.typed('Message'):
        if graph.one(message, O + 'messageStatus') not in {'DRAFT', 'SENT', 'ACKNOWLEDGED'}:
            raise ValueError('Invalid communication status')
        if not all(graph.one(message, O + k) for k in ['source', 'target', 'summary']):
            raise ValueError('Message needs source, target and summary')
        if graph.one(message, O + 'messageStatus') != 'DRAFT' and not graph.one(message, O + 'externalReference'):
            raise ValueError('Sent/acknowledged communication needs an actual receipt reference')
    for node in graph.typed('Recommendation'):
        if graph.one(node, O + 'status') not in {'PROPOSED', 'ACCEPTED', 'REJECTED'} or not graph.values(node, O + 'affects') or not graph.one(node, O + 'summary') or not graph.one(node, O + 'basis'):
            raise ValueError('Recommendation needs a status, affected nodes, summary and basis')
    return {'status': 'VALID', 'tasks': len(graph.typed('Task')), 'revision': int(graph.one(p, O + 'revision')), 'scope': 'Structure, local provenance and workflow guards; proof semantics and external receipts require agent review.'}


def reconcile(graph, ontology):
    phase_order = {p['id']: p['order'] for p in phases(ontology)}
    # Status changes below never create or remove DONE, so this is computed once.
    first_open = min((phase_order.get(graph.one(t, O + 'phase'), 999) for t in graph.typed('Task')
                      if graph.one(t, O + 'status') != 'DONE'), default=None)
    for task in graph.typed('Task'):
        status = graph.one(task, O + 'status')
        if status == 'DONE':
            continue
        deps = graph.values(task, O + 'dependsOn')
        unmet = any((graph.has_type(d, 'Task') and graph.one(d, O + 'status') != 'DONE') or (graph.has_type(d, 'Artifact') and graph.one(d, O + 'status') != 'CURRENT') for d in deps)
        current_order = phase_order.get(graph.one(task, O + 'phase'))
        if current_order is None:
            raise ValueError('Unknown task phase')
        unmet |= first_open is not None and first_open < current_order
        if active_blocks(graph, task):
            graph.set(task, O + 'status', 'BLOCKED')
        elif unmet:
            graph.set(task, O + 'status', 'TODO')
        elif status in {'TODO', 'BLOCKED'}:
            graph.set(task, O + 'status', 'READY')


def apply_record(graph, record, root, ontology):
    allowed = {'id', 'type', 'phase'} | LISTS | LITERALS
    if not isinstance(record, dict) or record.get('type') not in TYPES - {'Event'} or set(record) - (allowed | (TASK_DETAILS if record.get('type') == 'Task' else set())):
        raise ValueError('Unknown record type or fields')
    node = identifier(graph, record.get('id'))
    previous_triples = graph.about(node)
    original_type = graph.values(node, TYPE)
    if original_type and original_type != [O + record['type']]:
        raise ValueError('Changing a node class is unsupported')
    previous_hash = graph.one(node, O + 'contentHash')
    graph.set(node, TYPE, O + record['type'], True)
    graph.set(node, O + 'belongsTo', project(graph), True)
    for key, value in record.items():
        if key in {'id', 'type'} or key in TASK_DETAILS:
            continue
        predicate = O + key
        graph.remove(node, predicate)
        if value is None:
            continue
        if key == 'phase':
            graph.add(node, predicate, O + value, True)
        elif key in RESOURCES:
            items = value if isinstance(value, list) else [value]
            for item in items:
                target = project(graph) if item == 'project' else identifier(graph, item)
                graph.add(node, predicate, target, True)
        elif key in LISTS:
            if not isinstance(value, list):
                raise ValueError('List required for ' + key)
            for item in value:
                graph.add(node, predicate, item)
        else:
            if isinstance(value, (dict, list)):
                raise ValueError('Literal field must be a scalar')
            graph.add(node, predicate, str(value).lower() if isinstance(value, bool) else value)
    if not graph.one(node, O + 'createdAt'):
        graph.add(node, O + 'createdAt', stamp())
    changed = bool(record['type'] == 'Artifact' and previous_hash and previous_hash != graph.one(node, O + 'contentHash'))
    changed |= record['type'] == 'Task' and record.get('status') in {'TODO', 'READY', 'RUNNING', 'BLOCKED'}
    changed |= bool(previous_triples) and record['type'] in {'Contract', 'Requirement', 'Decision'} and previous_triples != graph.about(node)
    if changed:
        for dep in reachable(graph, {node}) - {node}:
            if graph.has_type(dep, 'Artifact'):
                graph.set(dep, O + 'status', 'STALE')
            elif graph.has_type(dep, 'Task'):
                graph.set(dep, O + 'status', 'TODO')
    if record['type'] in {'Warning', 'Blocker'}:
        for affected in graph.typed('Task'):
            if active_blocks(graph, affected):
                graph.set(affected, O + 'status', 'BLOCKED')
                for dep in reachable(graph, {affected}) - {affected}:
                    if graph.has_type(dep, 'Task'):
                        graph.set(dep, O + 'status', 'TODO')
    reconcile(graph, ontology)
    validate(graph, root, ontology, check_task_records=False)
    return node


def snapshot(graph, ontology, root, focus=None, budget=4000, compact=False):
    validate(graph, root, ontology)
    tasks = graph.typed('Task')
    if focus:
        selected = identifier(graph, focus)
        if selected not in tasks:
            raise ValueError('Unknown focus task')
    else:
        order = {p['id']: p['order'] for p in phases(ontology)}
        eligible = [t for t in tasks if graph.one(t, O + 'status') in {'READY', 'RUNNING'}]
        selected = min(eligible, key=lambda t: (order[graph.one(t, O + 'phase')], t)) if eligible else None
    done = sum(float(graph.one(t, O + 'weight', '1')) for t in tasks if graph.one(t, O + 'status') == 'DONE')
    total = sum(float(graph.one(t, O + 'weight', '1')) for t in tasks)
    def node_data(node):
        data = {'id': short(node), 'type': graph.one(node, TYPE).removeprefix(O)}
        for _, pred, value, resource in sorted(t for t in graph.about(node) if t[1] != TYPE):
            key = pred.removeprefix(O)
            data.setdefault(key, []).append(short(value) if resource and value.startswith(project(graph) + '/') else value)
        return data
    packet = {'project': graph.one(project(graph), O + 'title'), 'revision': int(graph.one(project(graph), O + 'revision')), 'progress': {'completed_weight': done, 'total_weight': total, 'percent': round(100 * done / total, 2) if total else None, 'definition': 'Evidence-gated DONE task weights / all task weights; not confidence or likelihood'}, 'active_task': node_data(selected) if selected else None, 'workflow_skill': None, 'engineering_candidates': [], 'context': [], 'evidence': [], 'uncertainty': [], 'warnings': [], 'blockers': [], 'recommendations': [], 'communication': [], 'task_index': [{'id': short(t), 'phase': graph.one(t, O + 'phase').removeprefix(O), 'status': graph.one(t, O + 'status')} for t in tasks[:TASK_LIMIT]], 'task_count': len(tasks), 'task_index_remaining': max(0, len(tasks) - TASK_LIMIT)}
    relevant = {project(graph)}
    if selected:
        relevant.add(selected)
        # Bound context to direct dependencies and their accepted artifacts.
        for pred in ['dependsOn', 'usesArtifact', 'derivedFrom']:
            relevant.update(graph.values(selected, O + pred))
        for predecessor in list(relevant):
            if graph.has_type(predecessor, 'Task'):
                relevant.update(graph.values(predecessor, O + 'usesArtifact'))
        phase = next(p for p in phases(ontology) if p['id'] == graph.one(selected, O + 'phase'))
        record = graph.one(selected, O + 'taskRecord')
        if record:
            details = json.loads(task_path(root, selected).read_text(encoding='utf-8'))
            packet['active_task']['last_update'] = details.get('lastUpdate', details['updatedAt'])
            packet['active_task']['record_path'] = record
            if details.get('description'):
                packet['active_task']['description'] = details['description']
            # Task-owned evidence is reference metadata, not a verified PASS claim.
            # Real completion gates still require independently checked RDF Evidence.
            for source, output in [('evidence', 'task_evidence_refs'),
                                   ('proofs', 'task_proof_refs'),
                                   ('files', 'task_file_refs')]:
                if details.get(source):
                    packet['active_task'][output] = details[source]
        packet['workflow_skill'] = phase['skill']
        packet['engineering_candidates'] = phase['engineering']
        packet['context'] = [node_data(n) for n in sorted(relevant - {selected, project(graph)})]
        packet['completion_gates'] = task_gate(graph, selected, root)
    for evidence in graph.typed('Evidence'):
        if graph.one(evidence, O + 'supports') in relevant:
            item = node_data(evidence); item['current_provenance_pass'] = evidence_valid(graph, evidence, root)
            packet['evidence'].append(item)
    for kind, field in [('ConfidenceAssessment', 'uncertainty'), ('LikelihoodAssessment', 'uncertainty'), ('Warning', 'warnings'), ('Blocker', 'blockers'), ('Recommendation', 'recommendations'), ('Message', 'communication')]:
        for node in graph.typed(kind):
            targets = set(graph.values(node, O + 'affects') + graph.values(node, O + 'assesses') + graph.values(node, O + 'source') + graph.values(node, O + 'target'))
            if targets & relevant and (kind not in {'Warning', 'Blocker'} or graph.one(node, O + 'status') == 'OPEN'):
                packet[field].append(node_data(node))
    if not selected:
        packet['blockers'] = [node_data(n) for n in graph.typed('Blocker') if graph.one(n, O + 'status') == 'OPEN']
        packet['warnings'] = [node_data(n) for n in graph.typed('Warning') if graph.one(n, O + 'status') == 'OPEN']
        packet['next_action'] = 'Review blocked/unmet dependencies; DONE is not assumed when no task is ready.'
    if compact and selected:
        # Output-focused projection; full graph remains validated, unmodified and authoritative.
        # Preserve all blockers, uncertainty, required evidence and completion gates.
        def pick(item, keys):
            return {key: item[key] for key in keys if key in item}

        active = ('id', 'type', 'title', 'owner', 'status', 'phase',
                  'requiredKind', 'dependsOn', 'usesArtifact', 'derivedFrom',
                  'last_update', 'record_path', 'description', 'task_evidence_refs',
                  'task_proof_refs', 'task_file_refs')
        context = ('id', 'type', 'title', 'status', 'phase', 'owner',
                   'kind', 'path', 'summary', 'requiredKind',
                   'dependsOn', 'usesArtifact')
        evidence = ('id', 'type', 'supports', 'outcome', 'proofPath',
                    'current_provenance_pass')
        signals = ('id', 'type', 'status', 'summary', 'severity', 'blocking',
                   'affects', 'assesses', 'source', 'target', 'messageStatus',
                   'externalReference', 'method', 'rationale', 'value',
                   'calibrated', 'eventScope', 'timeHorizon', 'basis')
        full = packet
        packet = {
            'project': full['project'],
            'revision': full['revision'],
            'task_count': full['task_count'],
            'active_task': pick(full['active_task'], active),
            'workflow_skill': full['workflow_skill'],
            'progress': {'percent': full['progress']['percent']},
            'completion_gates': full['completion_gates'],
        }
        if full['engineering_candidates']:
            packet['engineering_candidates'] = full['engineering_candidates']
        for name, fields in [('context', context), ('evidence', evidence),
                             ('uncertainty', signals), ('warnings', signals),
                             ('blockers', signals), ('recommendations', signals),
                             ('communication', signals)]:
            if full[name]:
                packet[name] = [pick(item, fields) for item in full[name]]
    estimate = math.ceil(len(json.dumps(packet, ensure_ascii=False).encode('utf-8')) / 3)
    packet['context_budget'] = {'estimate': estimate, 'limit': budget, 'overflow': estimate > budget,
                                'method': 'UTF-8 bytes/3 approximation; not billed tokens'}
    return packet


def initialize(name, title, output, ontology, scale='large', create_records=False):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', name):
        raise ValueError('Project ID must use lowercase hyphen-case')
    if output.exists():
        raise ValueError('Refuse to overwrite existing project state')
    graph = Store(); p = O + 'project:' + name
    graph.add(p, TYPE, O + 'Project', True); graph.add(p, O + 'title', title); graph.add(p, O + 'revision', 0)
    if scale not in {'small', 'medium', 'large'}:
        raise ValueError('Scale must be small, medium or large')
    selected = phases(ontology)
    if scale == 'small':
        selected = selected[:1]
    elif scale == 'medium':
        selected = [p for p in selected if p['id'] in {O + 'discover', O + 'build', O + 'verify'}]
    previous = None
    for phase in selected:
        phase_name = phase['id'].removeprefix(O)
        task = p + '/task-' + phase_name
        graph.add(task, TYPE, O + 'Task', True); graph.add(task, O + 'phase', phase['id'], True); graph.add(task, O + 'belongsTo', p, True)
        graph.add(task, O + 'title', phase_name.capitalize() + ' project work')
        graph.add(task, O + 'owner', 'coordinator')  # Default unit weight is implicit.
        graph.add(task, O + 'requiredKind', phase['required_kind'])
        graph.add(task, O + 'status', 'TODO' if previous else 'READY')
        if previous:
            graph.add(task, O + 'dependsOn', previous, True)
        previous = task
    output.parent.mkdir(parents=True, exist_ok=True)
    validate(graph, output.parent, ontology)
    if create_records:
        for task in graph.typed('Task'):
            save_task_document(graph, task, output.parent, 0)
        validate(graph, output.parent, ontology)
    graph.write(output)
    return graph


def bootstrap(root, ontology, name=None, title=None, dry_run=False):
    """Create or validate root state without resetting an existing project."""
    root = root.resolve()
    if not root.is_dir():
        raise ValueError('Project root must be an existing directory')
    path = root / 'knowledge.owl'
    if path.is_symlink():
        raise ValueError('Canonical state must not be a symlink')
    if dry_run:
        # Preview only: nothing is written, so the user can approve first.
        if path.exists():
            return {'state': str(path), 'created': False, 'dry_run': True,
                    'would_create': [], 'proposal': {'scale': 'existing'}}
        proposal = project_scale(root)
        count = {'small': 1, 'medium': 3, 'large': 7}[proposal['scale']]
        tasks = [p['id'].removeprefix(O) for p in phases(ontology)]
        tasks = tasks[:1] if count == 1 else [t for t in tasks if t in {'discover', 'build', 'verify'}] if count == 3 else tasks
        return {'state': str(path), 'created': False, 'dry_run': True, 'proposal': proposal,
                'would_create': ['knowledge.owl'] + ['.ontolink/tasks/task-' + t + '.json' for t in tasks]}
    lock = path.with_suffix('.owl.lock')
    acquire_lock(lock)
    try:
        created = not path.exists()
        proposal = project_scale(root) if created else {'scale': 'existing', 'strategy': 'Preserve established tasks'}
        if created:
            inferred = re.sub(r'[^a-z0-9]+', '-', root.name.lower()).strip('-')[:64] or 'project'
            graph = initialize(name or inferred, title or root.name, path, ontology, scale=proposal['scale'], create_records=True)
        else:
            try:
                graph = Store.read(path)
            except ParseError as error:
                raise ValueError('Invalid canonical RDF/XML state; preserve and repair it') from error
            validate(graph, root, ontology)
        return {'state': str(path), 'created': created, 'proposal': proposal, 'context': snapshot(graph, ontology, root)}
    finally:
        lock.unlink(missing_ok=True)


def update_file(path, record, expected, ontology):
    # Lock file plus compare-and-swap prevents two cooperating writers from losing updates.
    lock = path.with_suffix(path.suffix + '.lock')
    acquire_lock(lock)
    temporary = None
    try:
        graph = Store.read(path); p = project(graph)
        actual = int(graph.one(p, O + 'revision'))
        if expected != actual:
            raise ValueError(f'Revision conflict: expected {expected}, found {actual}; reread state')
        updated = copy.deepcopy(graph)
        node = apply_record(updated, record, path.parent, ontology)
        updated.set(p, O + 'revision', actual + 1)
        # Store only latest task updates; do not append Event nodes or receipts.
        excluded = {O + 'taskRecord', O + 'taskRecordHash', O + 'updatedAt'}
        def state_of(g, task):
            return {triple for triple in g.about(task) if triple[1] not in excluded}
        related = {node} | set(updated.values(node, O + 'supports'))
        related |= set(updated.values(node, O + 'affects'))
        related |= set(updated.values(node, O + 'assesses'))
        related |= set(updated.values(node, O + 'target'))
        touching = reachable(updated, related) | related
        affected = [task for task in updated.typed('Task')
                    if (record['type'] == 'Task' and task == node)
                    or state_of(updated, task) != state_of(graph, task)
                    or task in touching]
        backups = {task_path(path.parent, task):
                   (task_path(path.parent, task).read_bytes()
                    if task_path(path.parent, task).exists() else None)
                   for task in affected}
        # The old auto-generated Event nodes are retired only when nobody references them.
        legacy_events = set()
        for event in updated.typed('Event'):
            if (re.fullmatch(r'.*/event-[0-9]+', event)
                    and updated.one(event, O + 'action') == 'record-upsert'
                    and not any(t[3] and t[2] == event for t in updated.triples)):
                legacy_events.add(event)
        if legacy_events:
            updated.triples = {triple for triple in updated.triples
                               if triple[0] not in legacy_events}
        archive = None
        try:
            for task in affected:
                save_task_document(updated, task, path.parent, actual + 1,
                                   record if task == node and record['type'] == 'Task' else None)
            validate(updated, path.parent, ontology)
            # A checkpoint is preserved before compaction or at bounded large revisions.
            if legacy_events or (path.stat().st_size > 150_000 and actual % 50 == 0):
                archive_dir = path.parent / '.ontolink' / 'archive'
                if archive_dir.is_symlink():
                    raise ValueError('Archive directory cannot be a symlink')
                archive_dir.mkdir(parents=True, exist_ok=True)
                archive = archive_dir / ('knowledge-revision-' + str(actual) + '.owl')
                with archive.open('xb') as stream:
                    stream.write(path.read_bytes())
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='ontolink-', suffix='.owl', delete=False) as tmp:
                temporary = Path(tmp.name)
            updated.write(temporary)
            os.replace(temporary, path)
        except Exception:
            for record_path, original in backups.items():
                if original is None:
                    record_path.unlink(missing_ok=True)
                else:
                    record_path.write_bytes(original)
            raise
        return {'revision': actual + 1, 'recorded': short(node),
                'task_records_updated': len(affected),
                'archive': str(archive.relative_to(path.parent)) if archive else None,
                'invalidated': [short(a) for a in updated.typed('Artifact')
                                if updated.one(a, O + 'status') == 'STALE']}
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ontology', type=Path, default=ONTOLOGY)
    parser.add_argument('--pretty', action='store_true', help='Indented JSON for humans (default: compact)')
    sub = parser.add_subparsers(dest='command', required=True)
    boot = sub.add_parser('bootstrap', help='Create or reuse knowledge.owl at the project root')
    boot.add_argument('--root', type=Path, default=Path.cwd())
    boot.add_argument('--project'); boot.add_argument('--title')
    boot.add_argument('--dry-run', action='store_true', help='Show what would be created; write nothing')
    init = sub.add_parser('init'); init.add_argument('--project', required=True); init.add_argument('--title', required=True); init.add_argument('--output', type=Path, required=True); init.add_argument('--scale', choices=['small', 'medium', 'large'], default='small')
    for command in ['validate', 'context', 'record']:
        child = sub.add_parser(command); child.add_argument('--state', type=Path, required=True)
        if command == 'context':
            child.add_argument('--task'); child.add_argument('--budget', type=int, default=4000)
            child.add_argument('--compact', action='store_true')
        if command == 'record':
            source = child.add_mutually_exclusive_group(required=True)
            source.add_argument('--input', type=Path)
            source.add_argument('--json', help='Inline JSON avoids extra payload files')
            child.add_argument('--expected-revision', type=int, required=True)
    args = parser.parse_args(); ontology = Store.read(args.ontology)
    try:
        if args.command == 'bootstrap':
            result = bootstrap(args.root, ontology, args.project, args.title, args.dry_run)
        elif args.command == 'init':
            g = initialize(args.project, args.title, args.output, ontology, scale=args.scale, create_records=True); result = snapshot(g, ontology, args.output.parent)
        elif args.command == 'record':
            result = update_file(args.state, json.loads(args.json if args.json is not None else args.input.read_text(encoding='utf-8')), args.expected_revision, ontology)
        else:
            graph = Store.read(args.state)
            if args.command == 'validate':
                result = validate(graph, args.state.parent, ontology)
            else:
                if args.budget < 1:
                    raise ValueError('Budget must be positive')
                result = snapshot(graph, ontology, args.state.parent, args.task, args.budget,
                                  compact=args.compact)
        print(dumps(result, args.pretty))
    except (ValueError, OSError, TypeError, KeyError) as error:
        parser.exit(2, 'OntoLink: ' + str(error) + '\n')


if __name__ == '__main__':
    main()
