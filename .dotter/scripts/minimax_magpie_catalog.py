#!/usr/bin/env python3
"""Write magpie's provider entry into MiniMax Code's config.yaml.

MiniMax Code (mcode) keeps its models in a YAML file rather than a catalog
file, so there is nothing to overwrite like Codex's magpie-models.json or
Pi's models.json: the entry has to be spliced into a file mcode writes
itself. Magpie's own agent wiring writes the same entry
(custom_provider.magpie, yetone/magpie internal/agent/minimax.go), and the
shape comes from it:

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

Everything outside that entry stays byte for byte: mcode rewrites the file
for its own commands, and a defaultModel that names one of its own
providers is left alone. The entry is rebuilt only when it would change, so
a second run in a row writes nothing.
"""

import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = 'http://127.0.0.1:3425/v1'
PROVIDER = 'custom_provider:magpie/'
SETTINGS = Path(os.environ.get('FX_HOME') or Path.home() / '.config/fx') / 'settings.json'
ENV_FRAGMENT = Path.home() / '.config/environment.d/magpie.conf'
LOCAL_TOML = Path(__file__).resolve().parents[2] / '.dotter/local.toml'
FALLBACK_MODEL = 'auto/deepseek-v4.1-flash'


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
        f'      apiKey: {scalar(api_key())}',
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


def splice(lines: list, block: list) -> list:
    """Put block in as the custom_provider.magpie mapping, keeping the rest."""
    top = None
    for i, line in enumerate(lines):
        if re.fullmatch(r'custom_provider:\s*', line):
            top = i
            break
    if top is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return lines + ['custom_provider:'] + block

    end = len(lines)
    for i in range(top + 1, len(lines)):
        line = lines[i]
        if line.strip() and leading(line) == 0 and not line.lstrip().startswith('#'):
            end = i
            break

    entry = None
    for i in range(top + 1, end):
        if re.fullmatch(r'  magpie:\s*', lines[i]):
            entry = i
            break

    if entry is None:
        return lines[:end] + block + lines[end:]

    stop = entry + 1
    last = entry
    while stop < end and (not lines[stop].strip() or leading(lines[stop]) > 2):
        if lines[stop].strip():
            last = stop
        stop += 1
    return lines[:entry] + block + lines[last + 1 :]


def recorded_default() -> str:
    """The magpie model the reverse sync recorded from mcode's own picker."""
    try:
        data = tomllib.loads(LOCAL_TOML.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    value = ((data.get('variables') or {}).get('minimax') or {}).get('default_model')
    return value if isinstance(value, str) else ''


def drop_model_state(lines: list) -> list:
    """Drop the keys mcode derives for the previous defaultModel.

    mcode writes defaultModelContextWindow, defaultModelThinking and
    defaultModelVariant next to the model it starts on. A defaultModel this
    script moved must not keep the old model's variant: mcode re-derives all
    three from the model's own entry.
    """
    kept = []
    skip = 0
    for line in lines:
        if re.match(r'(?:defaultModelContextWindow|defaultModelThinking|defaultModelVariant):', line):
            skip = leading(line) + 1
            continue
        if skip and (not line.strip() or leading(line) >= skip):
            continue
        skip = 0
        kept.append(line)
    return kept


def set_default(lines: list, models: list) -> list:
    keys = [flat(model['id']) for model in models]
    for i, line in enumerate(lines):
        match = re.fullmatch(r'defaultModel:\s*(.*)', line)
        if not match:
            continue
        current = match.group(1).strip().strip('"').strip("'")
        if not current.startswith(PROVIDER):
            return lines  # one of MiniMax's own: the user's choice stays
        ref = current[len(PROVIDER) :]
        flat_ref = flat(ref)
        if flat_ref in keys:
            chosen = flat_ref
        else:
            # The model left the gateway. Go back to the one the picker saved,
            # not to a default the user never chose.
            recorded = flat(recorded_default()).removeprefix(PROVIDER)
            if recorded in keys:
                chosen = recorded
            elif flat(FALLBACK_MODEL) in keys:
                chosen = flat(FALLBACK_MODEL)
            else:
                chosen = keys[0]
        if chosen != ref:
            lines[i] = f'defaultModel: {PROVIDER}{chosen}'
            lines = drop_model_state(lines)
        return lines
    return lines


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else ''
    path = Path(arg) if arg else Path(os.environ.get('MINIMAX_DATA_DIR') or Path.home() / '.minimax') / 'config.yaml'
    if not path.is_file():
        return
    try:
        models = fetch_catalog()
    except (RuntimeError, OSError, ValueError, urllib.error.URLError) as error:
        print(f'[WARN] minimax catalog refresh failed: {error}', file=sys.stderr)
        raise SystemExit(1)

    text = path.read_text(encoding='utf-8')
    lines = set_default(splice(text.splitlines(), provider_block(models)), models)
    while lines and not lines[-1].strip():
        lines.pop()
    rebuilt = '\n'.join(lines) + '\n'
    if rebuilt == text:
        return
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(rebuilt, encoding='utf-8')
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


if __name__ == '__main__':
    main()
