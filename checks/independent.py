import json
from pathlib import Path
import subprocess
import sys

context = json.load(sys.stdin)
seen = {}
findings = []
for item in context['selected']:
    repo = Path(item['path'])
    if not repo.is_dir():
        continue
    def git(*args):
        return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    top = git('rev-parse', '--show-toplevel')
    common = git('rev-parse', '--path-format=absolute', '--git-common-dir')
    valid = (top.returncode == 0 and common.returncode == 0 and
             Path(top.stdout.strip()).resolve() == repo.resolve() and (repo / '.git').exists())
    path = item['relative_path']
    if not valid:
        findings.append({'path': path, 'message': 'Checkout is not an independent Git repository.'})
        continue
    common_path = Path(common.stdout.strip()).resolve()
    if common_path in seen:
        findings.append({'path': path, 'message': 'Checkout shares Git history with ' + seen[common_path] + '.'})
    else:
        seen[common_path] = path
json.dump(findings, sys.stdout)
