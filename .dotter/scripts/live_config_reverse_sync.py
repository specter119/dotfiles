#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["tomlkit"]
# ///
"""Read current local state from deployed agent configs and sync it
into .dotter/local.toml so that dotter templates use the live values."""

import json
import os
import re
from pathlib import Path

import tomlkit
from tomlkit.exceptions import ParseError

DOTTER_DIR = Path(__file__).resolve().parent.parent
LOCAL_TOML = DOTTER_DIR / 'local.toml'


def expand_path(value: str | Path) -> Path:
    return Path(os.path.expanduser(os.path.expandvars(str(value))))


def agent_path(env_name: str, fallback: str | Path, *parts: str) -> Path:
    raw = os.environ.get(env_name) or str(fallback)
    return expand_path(raw).joinpath(*parts)


XDG_CONFIG_HOME = expand_path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
PI_SETTINGS = agent_path('PI_CODING_AGENT_DIR', Path.home() / '.pi', 'settings.json')
DROID_SETTINGS = Path.home() / '.factory/settings.json'
OPENCODE_CONFIG = XDG_CONFIG_HOME / 'opencode' / 'opencode.jsonc'
CODEX_CONFIG = agent_path('CODEX_HOME', Path.home() / '.codex', 'config.toml')
ANTIGRAVITY_SETTINGS = agent_path('ANTIGRAVITY_CLI_HOME', Path.home() / '.config/antigravity', 'settings.json')
GLAB_CONFIG = XDG_CONFIG_HOME / 'glab-cli' / 'config.yml'
SCOOP_CONFIG = XDG_CONFIG_HOME / 'scoop' / 'config.json'
MAGPIE_SETTINGS = XDG_CONFIG_HOME / 'magpie' / 'settings.json'
FX_SETTINGS = agent_path('FX_HOME', XDG_CONFIG_HOME / 'fx', 'settings.json')
MINIMAX_CONFIG = agent_path('MINIMAX_DATA_DIR', XDG_CONFIG_HOME / 'minimax', 'config.yaml')
RCLONE_CONFIG = XDG_CONFIG_HOME / 'rclone' / 'rclone.conf'


def _is_live_file(path: Path) -> bool:
    """Check that a file exists and is not symlinked back to repo source.

    A symlink into the repo holds raw template syntax, not live state.
    """
    if not path.exists():
        return False
    real = path.resolve()
    return str(DOTTER_DIR.parent) not in str(real)


def read_json(path: Path) -> dict | None:
    """Read JSON from a live (non-template) file."""
    if not _is_live_file(path):
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def read_jsonc(path: Path) -> dict | None:
    """Read JSONC (JSON with comments) from path, stripping // comments."""
    if not _is_live_file(path):
        return None
    try:
        text = path.read_text()
        lines = [line for line in text.splitlines() if not re.match(r'^\s*//', line)]
        return json.loads('\n'.join(lines))
    except (json.JSONDecodeError, OSError):
        return None


def read_toml(path: Path) -> tomlkit.TOMLDocument | None:
    """Read TOML from a live (non-template) file."""
    if not _is_live_file(path):
        return None
    try:
        return tomlkit.parse(path.read_text())
    except (ParseError, OSError):
        return None


def read_rclone_token(path: Path) -> str | None:
    """Read the token value verbatim from the live rclone INI config."""
    if not _is_live_file(path):
        return None
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    section = ''
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1]
            continue
        if section != 'dropbox':
            continue
        key, separator, value = line.partition('=')
        if separator and key.strip() == 'token':
            return value.strip()
    return None


def ensure_table(doc: tomlkit.TOMLDocument, *keys: str) -> tomlkit.items.Table:
    current = doc
    for key in keys:
        if key not in current:
            current.add(key, tomlkit.table())
        current = current[key]
    return current


def sync_string(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync a string value into local.toml; non-string values are skipped."""
    if not isinstance(value, str) or table.get(key) == value:
        return False
    table[key] = value
    return True


def parse_glab_scalar_value(value: str) -> str:
    value = value.strip()
    if value.startswith('!!null '):
        value = value.removeprefix('!!null ').strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def parse_glab_timestamp_value(value: str) -> str:
    value = value.strip()
    if value.startswith('!!null '):
        return f'!!null {parse_glab_scalar_value(value)}'
    return parse_glab_scalar_value(value)


def normalize_trusted_folders(value: object) -> list[dict[str, str]]:
    """Normalize trustedFolders dict to an insertion-ordered list."""
    if not isinstance(value, dict):
        return []
    result: list[dict[str, str]] = []
    for path, meta in value.items():
        if isinstance(path, str) and isinstance(meta, dict):
            trusted_at = meta.get('trustedAt')
            if isinstance(trusted_at, str):
                result.append({'dir': path, 'trustedAt': trusted_at})
    return result


def normalize_existing_trusted_folders(value: object) -> list[dict[str, str]]:
    """Normalize TOML array-of-tables while preserving entry order."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, dict):
            result.append({
                'dir': str(item.get('dir', '')),
                'trustedAt': str(item.get('trustedAt', '')),
            })
    return result


def sync_trusted_folders(table: tomlkit.items.Table, key: str, value: object) -> bool:
    live = normalize_trusted_folders(value)
    existing = normalize_existing_trusted_folders(table.get(key, []))
    if existing == live:
        return False

    # Build array of tables preserving TOML block style
    aot = tomlkit.aot()
    for entry in live:
        t = tomlkit.table()
        t.add('dir', entry['dir'])
        t.add('trustedAt', entry['trustedAt'])
        aot.append(t)
    table[key] = aot
    return True


def normalize_trusted_workspaces(value: object) -> list[str]:
    """Normalize trustedWorkspaces list to sorted list of strings."""
    if not isinstance(value, list):
        return []
    result = sorted(str(item) for item in value if isinstance(item, str))
    return result


def sync_trusted_workspaces(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync trustedWorkspaces (array of strings) into local.toml."""
    live = normalize_trusted_workspaces(value)
    existing = normalize_trusted_workspaces(table.get(key, []))
    if existing == live:
        return False
    table[key] = live
    return True


def normalize_string_map(value: object) -> dict[str, str]:
    """Normalize a string-to-string map, dropping empty keys."""
    if not isinstance(value, dict):
        return {}
    return {str(key): str(val) for key, val in value.items() if isinstance(key, str) and key}


def sync_string_map(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync a string-to-string map into local.toml."""
    live = normalize_string_map(value)
    existing = normalize_string_map(table.get(key, {}))
    if existing == live:
        return False
    table[key] = live
    return True


def sync_string_list(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync an ordered string array into local.toml; order is the value."""
    if not isinstance(value, list):
        return False
    live = [item for item in value if isinstance(item, str) and item]
    if list(table.get(key, [])) == live:
        return False
    table[key] = live
    return True


def normalize_enabled_names(value: object) -> list[str]:
    """Normalize a name-to-true map to a sorted list of the names that are on."""
    if not isinstance(value, dict):
        return []
    return sorted(
        key
        for key, enabled in value.items()
        if isinstance(key, str) and key and enabled is True
    )


def sync_enabled_names(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync a name-to-true map as a sorted array of names in local.toml."""
    live = normalize_enabled_names(value)
    existing = normalize_trusted_workspaces(table.get(key, []))
    if existing == live:
        return False
    table[key] = live
    return True


def normalize_mcp_autonomy_overrides(value: object) -> list[dict[str, object]]:
    """Normalize mcpAutonomyOverrides to an ordered server/tool level list."""
    if not isinstance(value, dict):
        return []
    result: list[dict[str, object]] = []
    for server, config in value.items():
        if not isinstance(server, str) or not server or not isinstance(config, dict):
            continue
        tools = config.get('tools')
        if not isinstance(tools, dict):
            continue
        entries = [
            {'name': tool, 'level': level}
            for tool, level in tools.items()
            if isinstance(tool, str) and tool and isinstance(level, str) and level
        ]
        if entries:
            result.append({'name': server, 'tools': entries})
    return result


def normalize_existing_mcp_autonomy_overrides(value: object) -> list[dict[str, object]]:
    """Normalize the TOML array-of-tables back to the same shape."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        entries: list[dict[str, str]] = []
        tools = item.get('tools', [])
        if isinstance(tools, list):
            for tool in tools:
                if isinstance(tool, dict):
                    entries.append({
                        'name': str(tool.get('name', '')),
                        'level': str(tool.get('level', '')),
                    })
        result.append({'name': str(item.get('name', '')), 'tools': entries})
    return result


def sync_mcp_autonomy_overrides(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync per-MCP-tool autonomy levels (runtime-written) into local.toml."""
    live = normalize_mcp_autonomy_overrides(value)
    existing = normalize_existing_mcp_autonomy_overrides(table.get(key, []))
    if existing == live:
        return False

    overrides = tomlkit.aot()
    for server in live:
        server_table = tomlkit.table()
        server_table.add('name', server['name'])
        tools = tomlkit.aot()
        for tool in server['tools']:
            tool_table = tomlkit.table()
            tool_table.add('name', tool['name'])
            tool_table.add('level', tool['level'])
            tools.append(tool_table)
        server_table.add('tools', tools)
        overrides.append(server_table)
    table[key] = overrides
    return True


def normalize_extension_changelog_versions(value: object) -> list[dict[str, str]]:
    """Normalize pi's extensionChangelogVersions map to a sorted list.

    Live keys are JSON strings such as '{"source":"npm:pi-goal","scope":"user"}'.
    """
    if not isinstance(value, dict):
        return []
    result: list[dict[str, str]] = []
    for key, version in value.items():
        if not isinstance(key, str) or not isinstance(version, str):
            continue
        try:
            info = json.loads(key)
        except json.JSONDecodeError:
            continue
        if not isinstance(info, dict):
            continue
        source = info.get('source')
        scope = info.get('scope')
        if isinstance(source, str) and isinstance(scope, str):
            result.append({'source': source, 'scope': scope, 'version': version})
    return sorted(result, key=lambda entry: (entry['source'], entry['scope']))


def normalize_existing_extension_changelog_versions(
    value: object,
) -> list[dict[str, str]]:
    """Normalize TOML array-of-tables while preserving field order."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, dict):
            result.append({
                'source': str(item.get('source', '')),
                'scope': str(item.get('scope', '')),
                'version': str(item.get('version', '')),
            })
    return sorted(result, key=lambda entry: (entry['source'], entry['scope']))


def sync_extension_changelog_versions(
    table: tomlkit.items.Table,
    key: str,
    value: object,
) -> bool:
    """Sync pi per-extension changelog read receipts into local.toml."""
    live = normalize_extension_changelog_versions(value)
    existing = normalize_existing_extension_changelog_versions(table.get(key, []))
    if existing == live:
        return False

    aot = tomlkit.aot()
    for entry in live:
        t = tomlkit.table()
        t.add('source', entry['source'])
        t.add('scope', entry['scope'])
        t.add('version', entry['version'])
        aot.append(t)
    table[key] = aot
    return True


def normalize_projects(value: object) -> list[str]:
    """Normalize Codex projects table to trusted project paths in file order.

    Codex appends a newly trusted project to the end of the table, so the
    render must keep the live order instead of sorting: a sorted list would
    never match the file Codex wrote.
    """
    if not isinstance(value, dict):
        return []
    result: list[str] = []
    for path, project in value.items():
        if (
            isinstance(path, str)
            and path
            and path not in result
            and isinstance(project, dict)
            and project.get('trust_level') == 'trusted'
        ):
            result.append(path)
    return result


def normalize_project_list(value: object) -> list[str]:
    """Normalize a trusted project path list, preserving its order."""
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, str) and item not in result:
            result.append(item)
    return result


def sync_projects(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync trusted Codex project paths into local.toml in live order."""
    live = normalize_projects(value)
    existing = normalize_project_list(table.get(key, []))
    if existing == live:
        return False
    table[key] = live
    return True


def normalize_hook_states(value: object) -> list[dict[str, str]]:
    """Normalize Codex hooks.state table to sorted key/hash entries."""
    if not isinstance(value, dict):
        return []
    result = []
    for key, entry in value.items():
        if (
            isinstance(key, str)
            and key
            and isinstance(entry, dict)
            and isinstance(entry.get('trusted_hash'), str)
            and entry.get('trusted_hash')
        ):
            result.append({'key': key, 'trusted_hash': entry['trusted_hash']})
    return sorted(result, key=lambda item: item['key'])


def normalize_existing_hook_states(value: object) -> list[dict[str, str]]:
    """Normalize TOML array-of-tables to sorted list of {key, trusted_hash}."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, dict):
            result.append({
                'key': str(item.get('key', '')),
                'trusted_hash': str(item.get('trusted_hash', '')),
            })
    result.sort(key=lambda x: x['key'])
    return result


def sync_hook_states(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync Codex hook trust state (runtime-written) into local.toml."""
    live = normalize_hook_states(value)
    existing = normalize_existing_hook_states(table.get(key, []))
    if existing == live:
        return False
    table[key] = live
    return True


def _parse_glab_hosts(filepath: Path) -> dict[str, dict[str, str]] | None:
    """Extract all host fields from live glab config.yml.

    Returns dict keyed by hostname, each value is a dict of field-name -> field-value.
    """
    if not _is_live_file(filepath):
        return None
    text = filepath.read_text()
    result: dict[str, dict[str, str]] = {}
    current_host: str | None = None
    current_host_indent: int | None = None
    in_hosts = False
    for line in text.splitlines():
        stripped = line.rstrip()
        indent = len(stripped) - len(stripped.lstrip(' '))
        content = stripped.lstrip(' ')
        if not in_hosts:
            if re.match(r'^hosts:\s*', stripped):
                in_hosts = True
            continue
        # End of hosts section: non-indented non-comment non-empty line
        if content and indent == 0 and not content.startswith('#'):
            break
        if not content or content.startswith('#'):
            continue
        # Host block start: indented key colon
        if indent > 0 and content.endswith(':'):
            current_host = parse_glab_scalar_value(content.removesuffix(':'))
            current_host_indent = indent
            result[current_host] = {}
            continue
        # Host field: deeper indent under current host
        if current_host and current_host_indent is not None and indent > current_host_indent:
            kv_match = re.match(r'^([^:]+):\s*(.*)$', content)
            if kv_match:
                key = parse_glab_scalar_value(kv_match.group(1).strip())
                value = parse_glab_scalar_value(kv_match.group(2).strip())
                result[current_host][key] = value
    return result


def normalize_glab_hosts(
    value: object,
) -> list[tuple[str, tuple[tuple[str, str], ...]]]:
    """Normalize glab hosts while preserving non-host field order and raw values."""
    if not isinstance(value, dict):
        return []
    result: list[tuple[str, tuple[tuple[str, str], ...]]] = []
    for host, fields in value.items():
        if not isinstance(host, str) or not isinstance(fields, dict):
            continue
        normalized_fields: list[tuple[str, str]] = []
        for key, item in fields.items():
            if isinstance(key, str) and key != 'host' and isinstance(item, str):
                normalized_fields.append((key, item))
        result.append((host, tuple(normalized_fields)))
    result.sort(key=lambda x: x[0])
    return result


def normalize_existing_glab_hosts(
    value: object,
) -> list[tuple[str, tuple[tuple[str, str], ...]]]:
    """Normalize TOML glab host entries while preserving field order."""
    if not isinstance(value, list):
        return []
    result: list[tuple[str, tuple[tuple[str, str], ...]]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        host = item.get('host')
        if not isinstance(host, str) or not host:
            continue
        normalized_fields: list[tuple[str, str]] = []
        for key, item_value in item.items():
            if isinstance(key, str) and key != 'host' and isinstance(item_value, str):
                normalized_fields.append((key, item_value))
        result.append((host, tuple(normalized_fields)))
    result.sort(key=lambda x: x[0])
    return result


def sync_glab_hosts(table: tomlkit.items.Table, key: str, value: object) -> bool:
    """Sync glab hosts into local.toml as array-of-tables."""
    live = normalize_glab_hosts(value)
    existing = normalize_existing_glab_hosts(table.get(key, []))
    if not live and existing:
        return False
    if existing == live:
        return False

    aot = tomlkit.aot()
    for host, fields in live:
        host_table = tomlkit.table()
        host_table.add('host', host)
        for field, field_value in fields:
            host_table.add(field, field_value)
        aot.append(host_table)
    table[key] = aot
    return True


def sync_glab_config(doc: tomlkit.TOMLDocument) -> bool:
    """Reverse-sync glab runtime state and host fields from live config."""
    if not _is_live_file(GLAB_CONFIG):
        return False
    text = GLAB_CONFIG.read_text()

    ts_match = re.search(r'^last_update_check_timestamp:\s*(.+)$', text, re.MULTILINE)
    ts = parse_glab_timestamp_value(ts_match.group(1)) if ts_match else ''

    host_match = re.search(r'^host:\s*(.+)$', text, re.MULTILINE)
    default_host = parse_glab_scalar_value(host_match.group(1)) if host_match else ''

    ver_match = re.search(r'^last_seen_version:\s*(.+)$', text, re.MULTILINE)
    ver = parse_glab_scalar_value(ver_match.group(1)) if ver_match else ''

    glab_table = ensure_table(doc, 'variables', 'glab')
    changed = False
    changed |= sync_string(glab_table, 'default_host', default_host)
    changed |= sync_string(glab_table, 'last_update_check_timestamp', ts)
    changed |= sync_string(glab_table, 'last_seen_version', ver)
    changed |= sync_glab_hosts(glab_table, 'hosts', _parse_glab_hosts(GLAB_CONFIG) or {})
    return changed


def sync_minimax_config(doc: tomlkit.TOMLDocument) -> bool:
    """Reverse-sync the model mcode's own picker saved.

    config.yaml is a Dotter template in minimax-code/minimax/config.yaml; the
    other settings stay static there. mcode rewrites defaultModel when the
    user picks a model, so that one value is recorded in local.toml to keep
    the pick across machines and plan the template render around it.
    """
    if not _is_live_file(MINIMAX_CONFIG):
        return False
    try:
        text = MINIMAX_CONFIG.read_text()
    except OSError:
        return False
    match = re.search(r'^defaultModel:\s*(.+)$', text, re.MULTILINE)
    if not match:
        return False
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        value = value[1:-1]
    minimax_table = ensure_table(doc, 'variables', 'minimax-code')
    return sync_string(minimax_table, 'default_model', value)


def main() -> None:
    if LOCAL_TOML.exists():
        doc = tomlkit.parse(LOCAL_TOML.read_text())
    else:
        doc = tomlkit.document()

    changed = False

    # pi-agent: settings
    pi_data = read_json(PI_SETTINGS)
    if pi_data:
        pi_table = ensure_table(doc, 'variables', 'pi')
        changed |= sync_string(pi_table, 'default_model', pi_data.get('defaultModel'))
        changed |= sync_string(pi_table, 'default_provider', pi_data.get('defaultProvider'))
        changed |= sync_string(
            pi_table,
            'last_changelog_version',
            pi_data.get('lastChangelogVersion'),
        )
        changed |= sync_extension_changelog_versions(
            pi_table,
            'extension_changelog_versions',
            pi_data.get('extensionChangelogVersions', {}),
        )

    # droid: tool-managed trusted folders only
    droid_data = read_json(DROID_SETTINGS)
    if droid_data:
        droid_table = ensure_table(doc, 'variables', 'droid')
        changed |= sync_trusted_folders(
            droid_table,
            'trusted_folders',
            droid_data.get('trustedFolders', {}),
        )
        changed |= sync_enabled_names(
            droid_table,
            'enabled_plugins',
            droid_data.get('enabledPlugins', {}),
        )
        # Dismissed model banners and per-tool autonomy are written by droid's
        # UI; an absent key must not wipe the value kept in local.toml.
        if 'dismissedNewModels' in droid_data:
            changed |= sync_string_list(
                droid_table,
                'dismissed_new_models',
                droid_data['dismissedNewModels'],
            )
        if 'mcpAutonomyOverrides' in droid_data:
            changed |= sync_mcp_autonomy_overrides(
                droid_table,
                'mcp_autonomy_overrides',
                droid_data['mcpAutonomyOverrides'],
            )

    # magpie: settings the app writes that the template renders
    magpie_data = read_json(MAGPIE_SETTINGS)
    if magpie_data:
        magpie_table = ensure_table(doc, 'variables', 'magpie')
        changed |= sync_string(magpie_table, 'plugin_proxy', magpie_data.get('pluginProxy'))
        # The template renders modelWires only when it is non-empty, so an
        # absent key must not wipe the value kept in local.toml.
        if 'modelWires' in magpie_data:
            changed |= sync_string_map(magpie_table, 'model_wires', magpie_data['modelWires'])
        changed |= sync_string(magpie_table, 'checkin_at', magpie_data.get('checkinAt'))
        if 'pluginPageOrder' in magpie_data:
            changed |= sync_string_list(
                magpie_table, 'plugin_page_order', magpie_data['pluginPageOrder']
            )
        changed |= sync_enabled_names(
            magpie_table,
            'checkin_plugins',
            magpie_data.get('pluginCheckins', {}),
        )

    # opencode: model
    opencode_data = read_jsonc(OPENCODE_CONFIG)
    if opencode_data:
        opencode_table = ensure_table(doc, 'variables', 'opencode')
        changed |= sync_string(opencode_table, 'default_model', opencode_data.get('model'))

    # codex: model and trusted projects
    codex_data = read_toml(CODEX_CONFIG)
    if codex_data:
        codex_table = ensure_table(doc, 'variables', 'codex')
        changed |= sync_string(codex_table, 'model', codex_data.get('model'))
        changed |= sync_string(
            codex_table,
            'model_reasoning_effort',
            codex_data.get('model_reasoning_effort'),
        )
        changed |= sync_projects(
            codex_table,
            'projects',
            codex_data.get('projects', {}),
        )
        changed |= sync_hook_states(
            codex_table,
            'hook_states',
            codex_data.get('hooks', {}).get('state', {}),
        )

    # fx: the model its picker saved into the profile
    fx_data = read_json(FX_SETTINGS)
    if fx_data:
        fx_table = ensure_table(doc, 'variables', 'fx')
        changed |= sync_string(
            fx_table,
            'model',
            (fx_data.get('models') or {}).get('magpie'),
        )

    # minimax: the model mcode's picker saved
    changed |= sync_minimax_config(doc)

    # antigravity: trustedWorkspaces
    antigravity_data = read_json(ANTIGRAVITY_SETTINGS)
    if antigravity_data:
        antigravity_table = ensure_table(doc, 'variables', 'antigravity')
        changed |= sync_trusted_workspaces(
            antigravity_table,
            'trusted_workspaces',
            antigravity_data.get('trustedWorkspaces', []),
        )

    # scoop: lastupdate
    scoop_data = read_json(SCOOP_CONFIG)
    if scoop_data:
        scoop_table = ensure_table(doc, 'variables', 'scoop')
        changed |= sync_string(scoop_table, 'lastupdate', scoop_data.get('lastupdate'))

    # glab: runtime state + host container_registry_domains
    glab_changed = sync_glab_config(doc)
    changed |= glab_changed

    # rclone: Dropbox refresh token rotated by rclone itself
    rclone_token = read_rclone_token(RCLONE_CONFIG)
    if rclone_token:
        rclone_table = ensure_table(doc, 'variables', 'rclone', 'dropbox')
        changed |= sync_string(rclone_table, 'token', rclone_token)

    if changed:
        LOCAL_TOML.write_text(tomlkit.dumps(doc))


if __name__ == '__main__':
    main()
