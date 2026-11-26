import json
import os
import subprocess
import urllib.error
import urllib.request

try:
    with urllib.request.urlopen('https://ai-proxy.vk.team/', timeout=10) as response:
        print('PROXY_HTTP_STATUS', response.status, flush=True)
except urllib.error.HTTPError as exc:
    print('PROXY_HTTP_STATUS', exc.code, flush=True)
except Exception as exc:
    print('PROXY_CONNECTION_ERROR', type(exc).__name__, str(exc)[:200], flush=True)

for model in ('claude-sonnet-5-5', 'gpt-6.2-sol'):
    print('PROBE_START', model, flush=True)
    try:
        env = dict(os.environ, ANTHROPIC_MODEL=model)
        proc = subprocess.run(['timeout', '--kill-after=5s', '30s', 'claude', '-p', '--output-format', 'json', 'Reply with OK.'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True, timeout=40)
        print('PROBE_EXIT', model, proc.returncode, 'stdout_bytes', len(proc.stdout), 'stderr_bytes', len(proc.stderr), flush=True)
        try:
            result = json.loads(proc.stdout)
            print('PROBE_RESULT', model, 'is_error', result.get('is_error'), 'subtype', result.get('subtype'), flush=True)
        except (ValueError, AttributeError):
            print('PROBE_RESULT', model, 'not_json', flush=True)
    except subprocess.TimeoutExpired:
        print('PROBE_TIMEOUT', model, flush=True)
