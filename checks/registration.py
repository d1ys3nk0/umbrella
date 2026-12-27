import json
from pathlib import Path
import sys

context = json.load(sys.stdin)
root = Path(context['workspace_root'])
registered = {item['relative_path'] for item in context['repositories'] if not item['root']}
findings = []
directory = root / 'repositories'
if directory.is_dir():
    for child in sorted(directory.iterdir()):
        if child.is_dir() and not child.is_symlink() and (child / '.git').exists():
            relative = child.relative_to(root).as_posix()
            if relative not in registered:
                findings.append({'path': relative, 'message': 'Child checkout is not registered.'})
json.dump(findings, sys.stdout)
