"""Shared helpers for scripts that call the Apify API through the Apify CLI (`apify login`).

The token stays inside the CLI; scripts never read or print it.
"""
import json
import subprocess


def api_raw(*args: str, body: dict | None = None) -> str:
    cmd = ['apify', 'api', *args]
    if body is not None:
        cmd += ['-d', json.dumps(body)]
    return subprocess.run(cmd, capture_output=True).stdout.decode()


def api_json(*args: str, body: dict | None = None) -> dict:
    raw = api_raw(*args, body=body)
    data = json.loads(raw[raw.find('{'):])
    if 'error' in data:
        raise RuntimeError(data['error'])
    return data['data']


def wait_for_run(run: dict) -> dict:
    while run['status'] in ('READY', 'RUNNING'):
        try:
            run = api_json(f"v2/actor-runs/{run['id']}?waitForFinish=20")
        except ValueError:  # the CLI sometimes prints nothing when a long poll times out
            continue
    return run
