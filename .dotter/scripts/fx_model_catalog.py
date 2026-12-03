#!/usr/bin/env python3
"""Print fx's model capability catalog for the magpie gateway.

fx keeps one entry per model in its profile, under
providers.magpie.model_metadata. The gateway already serves every field that
entry needs on /v1/models, so the catalog is fetched at render time instead of
being tracked: no committed snapshot, and no call to the magpie binary, which
rewrites the whole profile as a side effect.

A gateway that cannot be reached keeps the previous catalog: the deployed
profile's own metadata, or {} on a machine that has none yet.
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
            match = re.match(r'\s*MAGPIE_API_KEY=(.*)', line)
            if match:
                return match.group(1).strip().strip('"\'')
    except OSError:
        pass
    return ''


def reasoning_efforts(entry: dict) -> dict:
    levels = entry.get('reasoning_levels') or entry.get('supported_reasoning_levels') or []
    efforts = []
    for item in levels:
        effort = item.get('effort') if isinstance(item, dict) else item
        if effort:
            efforts.append(str(effort))
    return {effort: {'reasoning_effort': effort} for effort in efforts}


def model_metadata(entry: dict) -> dict:
    metadata = {
        'supports_tool_use': bool(
            entry.get('tool_call') or 'tools' in (entry.get('supported_parameters') or [])
        ),
        'supports_vision': 'image' in ((entry.get('modalities') or {}).get('input') or []),
    }
    window = entry.get('context_window') or entry.get('context_length')
    if window:
        metadata['context_window'] = window
    # fx rejects an output limit that is not smaller than the context window;
    # the gateway reports them equal for the Grok families.
    max_output = entry.get('max_output_tokens')
    if max_output and (not window or max_output < window):
        metadata['max_output_tokens'] = max_output
    efforts = reasoning_efforts(entry)
    if efforts:
        metadata['reasoning_efforts'] = efforts
    return metadata


def fetch_catalog() -> dict:
    token = api_key()
    if not token:
        raise RuntimeError('MAGPIE_API_KEY is not set')
    request = urllib.request.Request(
        gateway_base() + '/models',
        headers={'Authorization': f'Bearer {token}'},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.load(response)
    models = payload.get('data') or payload.get('models') or []
    catalog = {}
    for model in models:
        if isinstance(model, dict) and model.get('id'):
            catalog[model['id']] = model_metadata(model)
    if not catalog:
        raise RuntimeError('the gateway returned no models')
    return catalog


def previous_catalog() -> dict:
    try:
        data = json.loads(SETTINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    provider = (data.get('providers') or {}).get('magpie') or {}
    metadata = provider.get('model_metadata')
    return metadata if isinstance(metadata, dict) else {}


def main() -> None:
    try:
        catalog = fetch_catalog()
    except (RuntimeError, OSError, ValueError, urllib.error.URLError) as error:
        catalog = previous_catalog()
        print(
            f'[WARN] fx model catalog refresh failed ({error}); '
            f'keeping {len(catalog)} previous entries',
            file=sys.stderr,
        )
    # Compact, like fx's own writer, and no trailing newline: this output is
    # pasted into the profile by the template.
    sys.stdout.write(json.dumps(catalog, separators=(',', ':'), ensure_ascii=False))


if __name__ == '__main__':
    main()
