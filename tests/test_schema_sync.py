import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analysis = load('analysis', 'schema-analysis.py')
model = load('model', 'model-run.py')


class SchemaAnalysisTests(unittest.TestCase):
    def test_finds_composition_changes(self):
        diff = {'paths': {'modified': {'/events': {'oneOf': {'modified': []}}}}, 'info': {'description': {'from': 'a', 'to': 'b'}}}
        self.assertEqual(list(analysis.complex_changes(diff)), ['paths/modified//events/oneOf'])
        self.assertEqual(list(analysis.complex_changes({'info': {'description': {'from': 'a', 'to': 'b'}}})), [])

    def test_real_oasdiff_reports_removed_operation_and_docs_only(self):
        old = {'openapi': '3.0.0', 'info': {'title': 'test', 'version': '1'}, 'paths': {'/x': {'get': {'responses': {'200': {'description': 'ok'}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'old.json', Path(tmp) / 'new.json'
            a.write_text(json.dumps(old))
            changed = json.loads(json.dumps(old))
            changed['paths'] = {}
            b.write_text(json.dumps(changed))
            result = subprocess.run(['python3', str(ROOT / 'scripts/schema-analysis.py'), str(a), str(b)], text=True, capture_output=True, check=True)
            self.assertIn('Потенциально ломающие', result.stdout)
            self.assertIn('/x', result.stdout)
            changed = json.loads(json.dumps(old))
            changed['info']['description'] = 'documentation'
            b.write_text(json.dumps(changed))
            result = subprocess.run(['python3', str(ROOT / 'scripts/schema-analysis.py'), str(a), str(b)], text=True, capture_output=True, check=True)
            self.assertIn('не обнаружены', result.stdout)
            self.assertNotIn('Требуют проверки', result.stdout)

    def test_request_required_and_response_enum_are_reported(self):
        old = {'openapi': '3.0.0', 'info': {'title': 'test', 'version': '1'}, 'paths': {'/x': {'get': {'parameters': [], 'responses': {'200': {'description': 'ok', 'content': {'application/json': {'schema': {'type': 'object', 'properties': {'status': {'type': 'string', 'enum': ['ok']}}}}}}}}}}}
        changed = json.loads(json.dumps(old))
        changed['paths']['/x']['get']['parameters'] = [{'name': 'token', 'in': 'query', 'required': True, 'schema': {'type': 'string'}}]
        changed['paths']['/x']['get']['responses']['200']['content']['application/json']['schema']['properties']['status']['enum'].append('new')
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'old.json', Path(tmp) / 'new.json'
            a.write_text(json.dumps(old)); b.write_text(json.dumps(changed))
            result = subprocess.run(['python3', str(ROOT / 'scripts/schema-analysis.py'), str(a), str(b)], text=True, capture_output=True, check=True)
            self.assertIn('new-required-request-parameter', result.stdout)
            self.assertIn('response-property-enum-value-added', result.stdout)


class ModelTests(unittest.TestCase):
    def test_retry_classification(self):
        self.assertTrue(model.retryable('HTTP 503 model unavailable'))
        self.assertTrue(model.retryable('model not found'))
        self.assertFalse(model.retryable('HTTP 401 invalid token'))
        self.assertFalse(model.retryable('ambiguous schema'))

    def test_summary_fallback_and_input_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bindir, inputs = tmp / 'bin', tmp / 'inputs'
            bindir.mkdir(); inputs.mkdir()
            for name in ('old.yaml', 'schema.yaml', 'schema.diff'):
                (inputs / name).write_text(name)
            claude = bindir / 'claude'
            claude.write_text('#!/usr/bin/env python3\nimport os,sys,json\nsys.stdin.read()\nif os.environ["ANTHROPIC_MODEL"] == "broken":\n print("HTTP 503", file=sys.stderr); sys.exit(1)\nprint(json.dumps({"is_error":False,"result":os.getcwd()}))\n')
            claude.chmod(0o755)
            env = dict(os.environ, PATH=str(bindir) + ':' + os.environ['PATH'], ANTHROPIC_AUTH_TOKEN='test', SUMMARY_MODELS='broken,good', SUMMARY_TIMEOUT_SECONDS='10')
            subprocess.run(['python3', str(ROOT / 'scripts/model-run.py'), 'summary', str(inputs)], env=env, check=True, capture_output=True)
            self.assertEqual(Path((inputs / 'summary.md').read_text().strip()).resolve(), inputs.resolve())

    def test_agent_fallback_starts_from_clean_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo, inputs, bindir = (root / x for x in ('repo', 'inputs', 'bin'))
            repo.mkdir(); inputs.mkdir(); bindir.mkdir()
            for cmd in (['init'], ['config', 'user.name', 'Test'], ['config', 'user.email', 'test@example.com']):
                subprocess.run(['git', '-C', str(repo), *cmd], check=True, capture_output=True)
            (repo / 'file').write_text('original')
            subprocess.run(['git', '-C', str(repo), 'add', 'file'], check=True)
            subprocess.run(['git', '-C', str(repo), 'commit', '-m', 'base'], check=True, capture_output=True)
            claude = bindir / 'claude'
            claude.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
file = pathlib.Path('file')
if os.environ['ANTHROPIC_MODEL'] == 'broken':
 file.write_text('partial'); pathlib.Path('untracked').write_text('partial'); print('503', file=sys.stderr); sys.exit(1)
assert file.read_text() == 'original' and not pathlib.Path('untracked').exists()
inputs = pathlib.Path(os.environ['TEST_INPUTS'])
(inputs/'status').write_text('success'); (inputs/'report.md').write_text('done')
print(json.dumps({'is_error':False,'result':'done'}))
''')
            claude.chmod(0o755)
            env = dict(os.environ, PATH=str(bindir) + ':' + os.environ['PATH'], ANTHROPIC_AUTH_TOKEN='test', AGENT_MODELS='broken,good', AGENT_TIMEOUT_SECONDS='10', TEST_INPUTS=str(inputs))
            subprocess.run(['python3', str(ROOT / 'scripts/model-run.py'), 'agent', str(inputs)], cwd=repo, env=env, check=True, capture_output=True)
            self.assertEqual((repo / 'file').read_text(), 'original')


if __name__ == '__main__':
    unittest.main()

class SyncIntegrationTests(unittest.TestCase):
    def test_agent_failure_creates_alert_without_cursor_or_partial_changes(self):
        import shutil
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            engine, schema, lib, bare, bin_dir = (root / x for x in ('engine', 'schema', 'lib', 'lib.git', 'bin'))
            shutil.copytree(ROOT / 'scripts', engine / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'instructions', engine / 'instructions')
            bin_dir.mkdir(); schema.mkdir(); lib.mkdir()
            def git(cwd, *args):
                return subprocess.run(['git', '-C', str(cwd), *args], check=True, text=True, capture_output=True).stdout.strip()
            for path in (schema, lib):
                git(path, 'init', '-b', 'main')
                git(path, 'config', 'user.name', 'Test')
                git(path, 'config', 'user.email', 'test@example.com')
            def spec(description):
                return json.dumps({'openapi': '3.0.0', 'info': {'title': 'test', 'version': '1', 'description': description}, 'paths': {}})
            (schema / 'schema.yaml').write_text(spec('old'))
            git(schema, 'add', '.')
            git(schema, 'commit', '-m', 'old')
            cursor = git(schema, 'rev-parse', 'HEAD')
            (schema / 'schema.yaml').write_text(spec('new'))
            git(schema, 'commit', '-am', 'new')
            (lib / '.schema-sync').write_text(cursor + '\n')
            (lib / 'code.txt').write_text('original\n')
            git(lib, 'add', '.')
            git(lib, 'commit', '-m', 'base')
            subprocess.run(['git', 'clone', '--bare', str(lib), str(bare)], check=True, capture_output=True)
            git_wrapper = bin_dir / 'git'
            real_git = shutil.which('git')
            git_wrapper.write_text('#!/bin/sh\nif [ "$1" = clone ]; then exec "' + real_git + '" clone --branch "$3" "$TEST_REMOTE" "$5"; fi\nexec "' + real_git + '" "$@"\n')
            git_wrapper.chmod(0o755)
            gh = bin_dir / 'gh'
            gh.write_text('''#!/usr/bin/env python3
import json, os, sys
args=sys.argv[1:]
with open(os.environ['TEST_GH_LOG'], 'a') as f: f.write(json.dumps(args)+'\\n')
if args[:2] == ['pr', 'list']: print('12' if os.environ.get('TEST_EXISTING') else '')
elif args[:2] == ['pr', 'create']: print('https://example.test/pr/1')
elif args[:2] == ['pr', 'view']: print(os.environ.get('TEST_PR_HEAD', ''))
sys.exit(0)
''')
            gh.chmod(0o755)
            claude = bin_dir / 'claude'
            claude.write_text('''#!/usr/bin/env python3
import json, os, pathlib, re, sys
if '--dangerously-skip-permissions' in sys.argv:
 if os.environ.get('TEST_AGENT_SUCCESS'):
  instruction = pathlib.Path('CLAUDE.md').read_text()
  pathlib.Path(re.search(r'Отчёт: (\\S+)', instruction).group(1).rstrip('.')).write_text('agent report')
  pathlib.Path(re.search(r'Статус: (\\S+)', instruction).group(1).rstrip('.')).write_text('success')
  pathlib.Path('code.txt').write_text('updated')
  print(json.dumps({'is_error':False,'result':'done'})); sys.exit(0)
 pathlib.Path('code.txt').write_text('partial')
 print('HTTP 503', file=sys.stderr); sys.exit(1)
sys.stdin.read(); print(json.dumps({'is_error':False,'result':'summary'}))
''')
            claude.chmod(0o755)
            env = dict(os.environ, PATH=str(bin_dir) + ':/private/tmp/schema-sync-bin:' + os.environ['PATH'], TEST_REMOTE=str(bare), TEST_GH_LOG=str(root / 'gh.log'), LIB_REPO='owner/lib', BASE_BRANCH='main', MODE='test', SCHEMA_PATH='schema.yaml', SETUP='true', BUILD='true', TEST='true', LINT='true', INSTRUCTIONS='go', AGENT_MODELS='broken', AGENT_TIMEOUT_SECONDS='10', SUMMARY_MODELS='ok', SUMMARY_TIMEOUT_SECONDS='10', ANTHROPIC_AUTH_TOKEN='test')
            git(bare, 'branch', 'schema-sync-test', 'main')
            result = subprocess.run(['bash', str(engine / 'scripts/sync.sh')], cwd=root, env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn('AI agent', result.stderr)
            self.assertEqual(git(bare, 'show', 'sync/schema-test:.schema-sync'), cursor)
            self.assertEqual(git(bare, 'show', 'sync/schema-test:code.txt'), 'original')
            alert = git(bare, 'show', 'sync/schema-test:.schema-sync-alert.md')
            self.assertIn('Синхронизация не выполнена', alert)
            self.assertIn(cursor, alert)
            self.assertIn('pr", "create', (root / 'gh.log').read_text())
            # An existing PR must keep exactly the same branch after another failure.
            before = git(bare, 'rev-parse', 'sync/schema-test')
            shutil.rmtree(root / 'library')
            env.update(TEST_EXISTING='1', TEST_PR_HEAD=before)
            result = subprocess.run(['bash', str(engine / 'scripts/sync.sh')], cwd=root, env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git(bare, 'rev-parse', 'sync/schema-test'), before)
            self.assertIn('issues/12/comments', (root / 'gh.log').read_text())
            shutil.rmtree(root / 'library')
            env['TEST_AGENT_SUCCESS'] = '1'
            result = subprocess.run(['bash', str(engine / 'scripts/sync.sh')], cwd=root, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git(bare, 'show', 'sync/schema-test:.schema-sync'), git(schema, 'rev-parse', 'HEAD'))
            self.assertEqual(git(bare, 'show', 'sync/schema-test:code.txt'), 'updated')
            files = git(bare, 'ls-tree', '-r', '--name-only', 'sync/schema-test')
            self.assertNotIn('.schema-sync-alert.md', files)
            before = git(bare, 'rev-parse', 'sync/schema-test')
            shutil.rmtree(root / 'library')
            env.update(TEST='false', TEST_PR_HEAD=before)
            result = subprocess.run(['bash', str(engine / 'scripts/sync.sh')], cwd=root, env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn('gates', result.stderr)
            self.assertEqual(git(bare, 'rev-parse', 'sync/schema-test'), before)
