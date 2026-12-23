# Live state and reverse sync

A template and a tool that rewrites the same file are two writers. Dotter sees a
changed target and refuses to deploy; a force deploy loses the tool's change.

## When to reverse sync

A value needs reverse sync when the tool modifies it and deploy would lose it:

1. **Machine-specific config** — the same setting differs across machines; the
   user switches it in the tool UI.
2. **Tool-side-effect state** — trusted folders, dismissed banners, and similar
   values the user does not treat as config.
3. **Time-sensitive markers** — version numbers, read receipts, changelog
   versions.
4. **Temporary workaround** — a model switch because a quota is exhausted.

A value does **not** need reverse sync when the user maintains it deliberately:
API keys, manually selected models, and plugin lists in `local.toml`, or static
content hardcoded in the template.

`pre_deploy.sh` runs `.dotter/scripts/live_config_reverse_sync.py` before
templates render. The script normalizes, compares, and writes only changed
values into `local.toml`.

Do not let a reverse-sync path write a machine-specific value into a tracked
file; the value belongs in `local.toml`.

## Match the tool's serialization

A tidy template drifts as soon as its bytes differ from the tool's writer.
Reproduce the tool's serializer:

- key order, indentation, and whether a key exists at all;
- an `omitempty` field renders as no key, not as `{}`;
- Go's `encoding/json` sorts map keys and writes a non-empty map multi-line, so
  a one-line `{ ... }` never matches;
- gate a collection key with `{{#if}}` so empty and non-empty renders both
  match, and keep the control inline (`{ {{~#each ...}}`; `{{{` parses as a
  triple-stash) so the bytes match;
- reverse-sync the values the tool writes back into `local.toml`;
- keys the tool derives belong in neither the template nor `local.toml`;
  rendering a copy makes every deploy skip.

`magpie/settings.json` pins `guideHidden` and `textSize` because magpie always
writes them, and renders `modelWires` and `pluginPageOrder` only when
non-empty because magpie omits them until set; `pluginPageOrder` keeps its
order, unlike the sorted name lists. `modelOutputs` and `modelCompacts` are
written whole in the template instead: they are the per-model reply limit and
compaction window the user sets by hand, the values change when the user says
so rather than when magpie runs, so the repo is their only writer and nothing
reverse-syncs them. `droid/config/settings.json` pins `ideExtensionPromptedAt`
for the same reason: droid writes it once, when it first offers the editor
extension. `agentContexts` is not rendered at all: it is
machine state magpie derives per local model, so a rendered copy drifts as soon
as another model is added. Drop it from the live file instead of tracking it.

`fx/fx/settings.json` is one compact line, because fx writes compact JSON with
keys in insertion order and a trailing newline; the catalog helper emits compact
JSON without a newline for the same reason, and `prek.toml` keeps the template
out of `check-json` and `pretty-format-json`, which would reformat its bytes.
Only `models.magpie` reverse-syncs, from the model fx's own picker saved.

## Local schema differences

When a variable is renamed or removed, update the tracked placeholder, template,
and documentation to the new schema. Do not silently migrate, copy, or delete a
legacy key in `local.toml`.

If a local schema still contains a legacy key, surface the difference and ask
the user whether to keep, migrate, or remove it. Deploy and reverse-sync scripts
must never make that choice automatically.

## Implementation

1. Declare the variable in `.dotter/global.toml` with its namespace and default.
2. Reference it in the template with `#each` / `#if`.
3. Add a normalize-compare-write `sync_*` function in
   `.dotter/scripts/live_config_reverse_sync.py`.
4. Register the call in `main()` in the corresponding agent block.
5. Run a dry-run deploy and confirm the render matches the live file.

Dotter loads `local.toml` before running the hook, so a value that changed since
the last deploy is not visible to the current render. The first deploy reports
`target contents were changed` and skips that file; the next deploy converges.
To converge in one pass, run
`uv run .dotter/scripts/live_config_reverse_sync.py && dotter deploy`.

Checks and evidence live in
`.agents/skills/dotfiles-live-state-review/SKILL.md`.

## Tool-owned config

A value the tool keeps in its own config file may be left untracked. Rendering a
template that pins the same keys gives the file two writers: the tool rewrites it
at start, and every later deploy either conflicts or reverts. `multica` is the
example: the unit only runs `multica daemon start`, and
`~/.multica/config.json` holds the endpoints next to the workspace token.

The trade is explicit: no variable means no placeholder, no reverse sync, and no
fresh-machine seed, so a machine that has never run the tool's own `config set`
starts from the tool's CLI defaults. Take this option when the file also carries
a credential, which the repo must never track; otherwise prefer a variable plus
reverse sync.

MiniMax Code is the opposite case. mcode reads `MINIMAX_DATA_DIR`, so
`minimax-code/environment.d/minimax.conf` moves its data dir from `~/.minimax`
to `~/.config/minimax`, and `minimax-code/minimax/config.yaml` is a template
there. mcode patches `defaultModel` when the user picks a model, appending it at
the end of the file; only that value reverse-syncs from `config.yaml` into
`local.toml` under `variables.minimax-code`, and the template keeps the key
last to match that position. The rest of the template's settings — log level,
data contribution, memory, safety checks, the derived default model window,
thinking effort and variant, permission mode, and the built-in MiniMax provider
catalog — are authored statically; a different mcode rewrite surfaces as a
deploy conflict. The `custom_provider.magpie` entry is not tracked: it is rendered at deploy time
from the gateway by `.dotter/scripts/minimax_magpie_catalog.py`, and its
`apiKey` stays the literal `${MAGPIE_API_KEY}` reference mcode resolves at
request time, so no gateway key is committed or deployed.

`minimax-code/minimax/mcp.json` is the MCP catalog beside it: MiniMax Code
reads it and does not rewrite it on every run, so it renders as a template. Two
things about that file are not optional. mcode accepts only the Agent Plugins
1.0 shape, with `$schema` and `mcpServers` as the only top-level keys and no
per-server description. And mcode expands `${VAR}` only in its provider
`apiKey` fields, not in an MCP header or environment value, as Pi and Droid do:
it sends that text literally. A server added from mcode's `/mcp` panel writes
this file, which makes the next deploy a conflict like any other template.

`bub/share/mcp.json` reads the same way: bub hands `mcpServers` to fastmcp,
which takes `url`, `headers` and `transport` as written and expands nothing. So
both files render the gateway key from `agent.magpie_apikey` instead of leaving
the reader's environment to fill it in.

Eta keeps config and data in one dir: `config.json`, `secret.key`,
`eta.sqlite`, sessions, agents and plugins all live under the same root.
`eta/config/environment.d/eta.conf` sets `ETA_DATA_DIR` to
`${XDG_DATA_HOME:-$HOME/.local/share}/eta/data` so that root sits apart from
the installer-managed binary under `eta/host/`. `config.json` is not templated:
it carries the provider `apiKey` and eta rewrites it. Moving an existing data
dir requires rewriting `project.path` rows in `eta.sqlite` (the built-in
agents' `cwd` under `<data>/agents/<id>`) and `cwd` in `sessions/*/meta.json`
while the service is stopped; restoring a backup taken before the move brings
the old paths back.

## Deploy conflict

A conflict means the live file changed. Extract the value into a variable or
accept the live value; do not reach for `--force` first. See
`deploy.md#deploy-workflow`.
