"""Generate local executable paths only; never copy credentials into plugin metadata."""
import json
from pathlib import Path

root=Path(__file__).resolve().parents[1]
(root/'mcp.json').write_text(json.dumps({
    '$schema':'https://agent-plugins.org/schemas/1.0.0/mcp.schema.json',
    'mcpServers':{'brainfarm_freefinance':{'type':'stdio',
        'command':str(root/'.venv/bin/brainfarm-freefinance'),
        'env':{'FREEFINANCE_CONFIG':str(root/'local/config.json')}}}},indent=2)+'\n')
print('Plugin configuration generated; contains local paths only, no credentials.')
