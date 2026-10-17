"""Fetch immutable upstream research references, never install their platforms."""
import hashlib
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'var/research-v2/upstream'
SOURCES = {
    'rdagent': ('microsoft/RD-Agent', '484776c211e4fbbeef03e0ec00d6bbee7362a4f4', [
        'LICENSE', 'rdagent/core/proposal.py', 'rdagent/components/workflow/rd_loop.py',
        'rdagent/scenarios/qlib/developer/feedback.py']),
    'qlib': ('microsoft/qlib', None, ['LICENSE', 'qlib/contrib/data/loader.py',
                                   'qlib/workflow/task/gen.py']),
}


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'QuantRadar2-research'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, (repo, commit, files) in SOURCES.items():
        if commit is None:
            commit = json.loads(fetch(f'https://api.github.com/repos/{repo}/commits/main'))['sha']
        entries = {}
        for file in files:
            url = f'https://raw.githubusercontent.com/{repo}/{commit}/{file}'
            content = fetch(url)
            path = OUT/name/file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            entries[file] = {'url': url, 'sha256': hashlib.sha256(content).hexdigest()}
        manifest[name] = {'repo': repo, 'commit': commit, 'files': entries}
    (OUT/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({k: v['commit'] for k, v in manifest.items()}))


if __name__ == '__main__':
    main()
