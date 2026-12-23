#!/usr/bin/env python3
"""Print magpie's provider block for MiniMax Code's config.yaml template.

MiniMax Code (mcode) keeps its models in config.yaml, so the custom provider
entry is rendered by the template through command_output instead of being
spliced into the deployed file after Dotter has already written it. Magpie's
own agent wiring writes the same entry (custom_provider.magpie, yetone/magpie
internal/agent/minimax.go), and the shape comes from it:

- api anthropic-messages at the gateway root: MiniMax Code's own API is
  Anthropic messages, and the gateway serves them.
- a model key spelled flat, "/" as "~": a model MiniMax Code hands a
  SubAgent must be "<provider>/<model>" with one slash in the whole, and the
  gateway unflattens the key back to the catalog id.
- thinking.effortOptions from the gateway's reasoning levels, plus
  compat.allowEmptySignature: the gateway stamps an empty signature on a
  thinking block for a model that is not Claude, and MiniMax Code reads that
  block as the model's own text unless the model allows it.
- headers User-Agent minimax-code, which is what MiniMax Code sends as a
  custom provider of its own.
- apiKey: the literal ${MAGPIE_API_KEY} reference mcode expands at request
  time. The deployed file keeps that reference, not the gateway key.

A gateway that cannot be reached keeps the previous entry from the deployed
config.yaml (or the legacy ~/.minimax file) so deploying offline does not drop
the catalog. No trailing newline: the output is pasted into the template.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = 'http://127.0.0.1:3425/v1'
SETTINGS = Path(os.environ.get('FX_HOME') or Path.home() / '.config/fx') / 'settings.json'
ENV_FRAGMENT = Path.home() / '.config/environment.d/magpie.conf'
LEGACY_CONFIG = Path.home() / '.minimax' / 'config.yaml'
API_KEY_REF = "      apiKey: '${MAGPIE_API_KEY}'"


def data_dir() -> Path:
    override = os.environ.get('MINIMAX_DATA_DIR', '').strip()
    if override:
        return Path(override)
    xdg = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return xdg / 'minimax'


def gateway_base() -> str:
    try:
        data = json.loads(SETTINGS.read_text(encoding='utf-8'))
        base = ((data.get('providers') or {}).get('magpie') or {}).get('base_url')
        if base:
            return str(base).rstrip('/')
    except (OSError, ValueError):
        pass
    return DEFAULT_BASE


def api_key() -> str:
    key = os.environ.get('MAGPIE_API_KEY', '').strip()
    if key:
        return key
    try:
        for line in ENV_FRAGMENT.read_text(encoding='utf-8').splitlines():
            match = re.match(r'^\s*MAGPIE_API_KEY=(.*)', line)
            if match:
                return match.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    return ''


def fetch_catalog() -> list:
    token = api_key()
    if not token:
        raise RuntimeError('MAGPIE_API_KEY is not set')
    request = urllib.request.Request(
        gateway_base() + '/models',
        headers={'Authorization': f'Bearer {token}'},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.load(response)
    models = [
        model
        for model in payload.get('data') or payload.get('models') or []
        if isinstance(model, dict) and model.get('id')
    ]
    if not models:
        raise RuntimeError('the gateway returned no models')
    return models


def flat(model_id: str) -> str:
    return model_id.replace('/', '~')


def scalar(value) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    # json's double-quoted escapes are YAML's, and a quoted scalar keeps a name
    # that starts with "[" or holds ":" from changing the document.
    return json.dumps(str(value), ensure_ascii=False)


def model_entry(model: dict) -> list:
    lines = ['name: ' + scalar(model.get('display_name') or model['id'])]
    window = model.get('context_window') or model.get('context_length')
    output = model.get('max_output_tokens')
    if window or output:
        lines.append('limit:')
        if window:
            lines.append(f'  context: {scalar(window)}')
        if output:
            lines.append(f'  output: {scalar(output)}')
    levels = []
    for item in model.get('reasoning_levels') or model.get('supported_reasoning_levels') or []:
        effort = item.get('effort') if isinstance(item, dict) else item
        if effort and effort not in ('none', 'off') and effort not in levels:
            levels.append(str(effort))
    lines.append(f'reasoning: {scalar(bool(levels))}')
    if levels:
        lines.append('thinking:')
        lines.append('  effortOptions:')
        lines.extend(f'    - {scalar(level)}' for level in levels)
        # MiniMax Code starts its own thinking models on high and asks for a
        # level it was given; a model without high gets no default.
        if 'high' in levels:
            lines.append('  defaultEffort: high')
    lines.append('compat:')
    lines.append('  allowEmptySignature: true')
    if 'image' in ((model.get('modalities') or {}).get('input') or []):
        lines.append('capabilities:')
        lines.append('  support_image: true')
    return lines


def provider_block(models: list) -> list:
    base = gateway_base()
    if base.endswith('/v1'):
        base = base[: -len('/v1')]
    lines = [
        '  magpie:',
        '    name: magpie',
        '    kind: custom',
        '    enabled: true',
        '    api: anthropic-messages',
        '    options:',
        API_KEY_REF,
        f'      baseURL: {scalar(base)}',
        '      authMode: api-key',
        '      headers:',
        '        User-Agent: minimax-code',
        '    models:',
    ]
    for model in models:
        lines.append(f'      {scalar(flat(model["id"]))}:')
        lines.extend(f'        {line}' for line in model_entry(model))
    return lines


def leading(line: str) -> int:
    return len(line) - len(line.lstrip(' '))


def previous_block(path: Path) -> list:
    """Lift the deployed custom_provider.magpie mapping, with env-key reference."""
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    top = next((i for i, line in enumerate(lines) if re.fullmatch(r'custom_provider:\s*', line)), None)
    if top is None:
        return []
    end = len(lines)
    for i in range(top + 1, len(lines)):
        line = lines[i]
        if line.strip() and leading(line) == 0 and not line.lstrip().startswith('#'):
            end = i
            break
    entry = next((i for i in range(top + 1, end) if re.fullmatch(r'  magpie:\s*', lines[i])), None)
    if entry is None:
        return []
    stop = entry + 1
    last = entry
    while stop < end and (not lines[stop].strip() or leading(lines[stop]) > 2):
        if lines[stop].strip():
            last = stop
        stop += 1
    block = lines[entry : last + 1]
    for i, line in enumerate(block):
        if re.match(r'\s*apiKey:\s*', line):
            indent = ' ' * leading(line)
            block[i] = indent + "apiKey: '${MAGPIE_API_KEY}'"
    return block


def fallback_block() -> list:
    for path in (data_dir() / 'config.yaml', LEGACY_CONFIG):
        block = previous_block(path)
        if block:
            return block
    return []


def main() -> None:
    try:
        models = fetch_catalog()
    except (RuntimeError, OSError, ValueError, urllib.error.URLError) as error:
        block = fallback_block()
        print(
            f'[WARN] minimax catalog refresh failed ({error}); '
            + ('keeping the previous custom_provider.magpie entry' if block else 'rendering an empty provider entry'),
            file=sys.stderr,
        )
        if not block:
            block = ['  {}']
    else:
        block = provider_block(models)
    # No trailing newline: the template places the next key after this output.
    sys.stdout.write('\n'.join(block))


if __name__ == '__main__':
    main()
