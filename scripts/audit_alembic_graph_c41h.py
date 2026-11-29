"""Offline full revision graph audit. Never imports migrations or Alembic env."""
import ast
import hashlib
import json
from pathlib import Path


def audit(directory):
    nodes = {}
    for path in sorted(Path(directory).glob('*.py')):
        values = {}
        for node in ast.parse(path.read_text(encoding='utf-8-sig')).body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name) and target.id in {
                        'revision', 'down_revision', 'depends_on', 'branch_labels'
                    }:
                        values[target.id] = ast.literal_eval(node.value)
        if path.name == '__init__.py':
            continue
        revision = values['revision']
        if not isinstance(revision, str) or revision in nodes:
            raise ValueError('invalid or duplicate revision: ' + str(revision))
        def sequence(value):
            return [] if value is None else [value] if isinstance(value, str) else list(value)
        nodes[revision] = dict(file=path.name,
            parents=sequence(values['down_revision']),
            dependencies=sequence(values.get('depends_on')),
            branch_labels=sequence(values.get('branch_labels')),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    visiting, visited, order = set(), set(), []
    def visit(revision):
        if revision in visiting:
            raise ValueError('cycle: ' + revision)
        if revision in visited:
            return
        if revision not in nodes:
            raise ValueError('missing revision: ' + revision)
        visiting.add(revision)
        for parent in nodes[revision]['parents'] + nodes[revision]['dependencies']:
            visit(parent)
        visiting.remove(revision)
        visited.add(revision)
        order.append(revision)
    for revision in nodes:
        visit(revision)
    parents = {p for n in nodes.values() for p in n['parents']}
    return dict(count=len(nodes), roots=sorted(r for r,n in nodes.items() if not n['parents']),
        heads=sorted(set(nodes)-parents), topological_order=order, nodes=nodes)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    print(json.dumps(audit(root/'backend/alembic/versions'), indent=2))
