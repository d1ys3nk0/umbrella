import json
import os
import pty
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
WS = os.environ.get('WS_BIN', 'ws')

class ContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'root'
        self.root.mkdir()
        self.env = os.environ | {'XDG_CONFIG_HOME': str(Path(self.temp.name) / 'config'), 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
        self.git('init', '-q')
        self.write('README.md', 'workspace\n')
        self.write('.gitignore', '/repositories/\n/.tmp/\n/data/\n')
        self.write('workspace.yml', f'version: 1\nroot:\n  trunk: main\nchildren:\n  - name: service\n    path: repositories/actual\n    url: example.invalid/service.git\n    trunk: main\nrules:\n  - name: umbrella\n    path: {SOURCE / "rules.yaml"}\n')
        self.git('add', 'README.md', '.gitignore', 'workspace.yml')
        self.child = self.root / 'repositories/actual'
        self.child.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(self.child)], check=True, env=self.env)
        master, slave = pty.openpty()
        try:
            trust = subprocess.Popen([WS, 'rules', 'trust', 'umbrella'], cwd=self.root, env=self.env, stdin=slave, stdout=slave, stderr=slave)
            os.write(master, b'y\n')
            self.assertEqual(trust.wait(timeout=10), 0)
        finally:
            os.close(master)
            os.close(slave)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True, env=self.env)

    def ws(self, *args):
        return subprocess.run([WS, *args], cwd=self.root, env=self.env, capture_output=True, text=True)

    def verify(self, code, expected):
        result = self.ws('verify', '--select', code, '--json')
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_minimal_and_populated_workspace(self):
        self.assertEqual(self.ws('verify').returncode, 0)
        self.write('docs/README.md', 'index')
        self.write('docs/GLOSSARY.md', 'glossary')
        self.write('docs/product/a-topic.md', 'topic')
        self.write('backlog/plans/261227120000-change.md', 'plan')
        self.assertEqual(self.ws('verify').returncode, 0)

    def test_missing_entrypoint(self):
        (self.root / 'README.md').unlink()
        self.verify('UMB-001', 1)

    def test_bad_layout(self):
        self.write('workspace.yml', (self.root / 'workspace.yml').read_text().replace('repositories/actual', 'nested/actual'))
        (self.root / 'nested/actual').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(self.root / 'nested/actual')], check=True, env=self.env)
        self.verify('UMB-002', 1)

    def test_missing_ignore_declaration(self):
        self.write('.gitignore', '/repositories/\n/.tmp/\n')
        self.verify('UMB-003', 1)

    def test_indexed_missing_child_file(self):
        self.write('repositories/indexed.txt', 'x')
        self.git('add', '-f', 'repositories/indexed.txt')
        (self.root / 'repositories/indexed.txt').unlink()
        self.verify('UMB-004', 1)

    def test_bad_plan_name(self):
        self.write('backlog/plans/bad.md', 'x')
        self.verify('UMB-005', 1)

    def test_unregistered_checkout(self):
        subprocess.run(['git', 'init', '-q', str(self.root / 'repositories/extra')], check=True, env=self.env)
        self.verify('UMB-006', 1)

    def test_untracked_registry(self):
        self.git('rm', '--cached', '.gitignore')
        self.verify('UMB-007', 1)

    def test_ineffective_ignore(self):
        self.write('.gitignore', '/repositories/\n/.tmp/\n')
        self.verify('UMB-008', 1)

    def test_archive_topic_names_and_historical_artifacts(self):
        self.write('archive/incidents/Bad_Name.md', 'incident')
        self.write('archive/artifacts/Old_Name.md', 'historical artifact')
        output = self.verify('UMB-009', 1)
        self.assertIn('archive/incidents/Bad_Name.md', output)
        self.assertNotIn('archive/artifacts/Old_Name.md', output)

    def test_bad_topic_name(self):
        self.write('docs/Bad_Name.md', 'x')
        self.verify('UMB-009', 1)

    def test_linked_child_shares_root_repository(self):
        import shutil
        shutil.rmtree(self.child)
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', 'commit', '-qm', 'fixture')
        self.git('worktree', 'add', '--detach', str(self.child), 'HEAD')
        self.assertIn('shares Git history', self.verify('UMB-010', 1))

    def test_child_without_git(self):
        (self.child / '.git').rename(self.child / 'former-git')
        output = self.verify('UMB-010', 2)
        self.assertIn('not an independent Git repository', output)

    def test_historical_exception_and_tool_owned_paths(self):
        self.write('backlog/plans/old.md', 'history')
        self.write('openspec/changes/archive/Old_Name.md', 'tool')
        config = self.root / 'workspace.yml'
        config.write_text(config.read_text() + 'exceptions:\n  - code: UMB-005\n    path: backlog/plans/old.md\n    reason: Preserved historical name.\n')
        self.assertEqual(self.ws('verify').returncode, 0)

    def test_partial_selection_preserves_registry(self):
        result = self.ws('verify', '--select', 'UMB-006', '--except', 'service', '--json')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('service', result.stdout)

class ManifestValidationTest(unittest.TestCase):
    def test_schema_and_documentation_references(self):
        import re
        try:
            import jsonschema
            import yaml
        except ImportError:
            self.skipTest('install jsonschema and PyYAML to validate the manifest')
        schema_path = os.environ.get('WS_RULES_SCHEMA')
        if not schema_path:
            self.skipTest('set WS_RULES_SCHEMA to Workspace Steward schema/rules.schema.json')
        schema = json.loads(Path(schema_path).read_text())
        manifest = yaml.safe_load((SOURCE / 'rules.yaml').read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(manifest, schema)
        for rule in manifest['rules']:
            with self.subTest(rule=rule['code']):
                document, anchor = rule['docs'].split('#', 1)
                content = (SOURCE / document).read_text()
                headings = re.findall(r'^#{1,6}\s+(.+?)\s*$', content, re.MULTILINE)
                anchors = {re.sub(r'[^a-z0-9 -]', '', heading.lower()).replace(' ', '-') for heading in headings}
                self.assertIn(anchor, anchors)
                self.assertIn(rule['code'], content)

if __name__ == '__main__':
    unittest.main()
