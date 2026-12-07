"""Runs the web page's own unit tests (web/tests, Node's built-in test runner) when Node is installed."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / 'web'


def find_node():
    node = shutil.which('node')
    if node is None and os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'nodejs' / 'node.exe'
        node = str(candidate) if candidate.exists() else None
    if node is None:
        return None
    version = subprocess.run([node, '--version'], capture_output=True, text=True).stdout
    match = re.match(r'v(\d+)\.(\d+)', version)
    # Running .ts files directly (type stripping) is on by default from Node 22.18 / 23.6.
    if not match or tuple(map(int, match.groups())) < (22, 18):
        return None
    return node


def test_browser_session_storage():
    node = find_node()
    if node is None:
        pytest.skip('Node 22.18+ is not installed')
    result = subprocess.run([node, '--test', 'tests/'], cwd=WEB, capture_output=True, text=True,
                            encoding='utf-8', timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
