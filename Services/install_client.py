"""Install a local plugin copy without overwriting an existing installation."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

def install(client):
    services = Path(__file__).resolve().parent
    if client == 'hermes':
        src = services / 'Hermes' / 'plugin'
        dest = Path(os.getenv('HERMES_HOME') or Path.home()/'.hermes') / 'plugins' / 'agentmemory'
    else:
        src = services / 'Antigravity'
        dest = Path.home()/'.gemini'/'config'/'plugins'/'agent-memory'
    dest = dest.absolute()
    if dest.exists() or dest.is_symlink() or dest.is_relative_to(src):
        raise SystemExit(f'目标已存在或路径冲突，未覆盖 {dest}')
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    if client == 'hermes':
        try:
            link = os.path.relpath(services.parent, dest)
        except ValueError:
            link = str(services.parent)  # Windows volumes differ
        (dest/'package-root.txt').write_text(link, encoding='utf8')
    else:
        config = dest/'mcp_config.json'
        data = json.loads(config.read_text('utf8'))
        server = data['mcpServers']['agent_memory']
        server['command'] = sys.executable
        server['args'][-2] = str(services/'memory.py')
        config.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    print(dest)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('client',choices=['hermes','antigravity'])
    install(parser.parse_args().client)


# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
