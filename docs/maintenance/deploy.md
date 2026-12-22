# Deploy

Scope: `.dotter/` scripts, cache, helpers, runtime artifacts, and the systemd
units they reload.

## Deploy workflow

1. Run `dotter deploy --dry-run --verbose` and read the diff.
2. A conflict means the live file changed. Extract the value into a variable or
   accept the live value.
3. `--force` is the last resort and needs the user's explicit approval.

Do not edit `.dotter/cache.toml` or `.dotter/cache/`; they are Dotter's state.
A dry run may read them.

## Scripts

`pre_deploy.sh` runs reverse sync, then `rbw sync`, so templates and post-deploy
scripts see current vault data. `post_deploy.sh` reloads systemd, refreshes
magpie artifacts, audits prek parser coverage, and fixes permissions. Both are
POSIX `sh`; call a Bash-only helper explicitly with `bash ...`.

- `pre_deploy.sh` aborts on WSL when interop is unusable: `powershell.exe` must
  resolve and return a non-empty `$env:USERPROFILE` and `$env:SCOOP`. The
  `wsl-win-home` template reads both through `command_output`, Dotter renders a
  failed command as an empty string, and `environment.d` rejects an empty
  assignment, so a gate is the only way to keep systemd from dropping the whole
  fragment. It runs before the reverse sync, so a broken host changes nothing.
- No literal `{{` in embedded code; Dotter would parse it as a template.
- Do not post-process a rendered template to remove residue. Fix the template.
- Do not write secrets or tool-generated runtime state from a post-deploy
  script into a repo-managed config.
- `pre_deploy.sh` does not depend on `enterprise-artifact` variables; registry
  credentials stay in that package.
- Keep the scripts idempotent: a second run must not change a correct artifact.

## Runtime artifacts

Runtime artifacts are owned by the tool that writes them. `post_deploy.sh`
refreshes the magpie provider/model artifacts and the derived agent catalogs;
the refresh functions live in `.dotter/scripts/`. Do not turn these artifacts
into templates or reverse-sync the provider list.

- `republish_magpie_settings` renames the rendered `magpie/settings.json` into
  place: magpie reads that file while it runs and must never see a truncated
  one.
- `refresh_magpie_codex_catalog` writes `~/.config/codex/magpie-models.json`
  from the gateway, not from `magpie codex`: that command rewrites the
  Dotter-owned `config.toml`.
- `refresh_magpie_pi_models` writes `~/.config/pi/models.json` from the gateway
  `/v1/models`, not from `magpie pi`: the host CLI's catalog lags the container
  gateway and drops models it already serves. Cost, promptCache and compat
  survive from the previous file when the id is unchanged, and the whole
  provider is pinned to the responses wire.
- `refresh_minimax_catalog` writes magpie's entry into MiniMax Code's own
  `~/.minimax/config.yaml` (`custom_provider.magpie`) from the gateway
  `/v1/models`. mcode has no catalog file to overwrite, and `mcode provider
  add` writes neither limits nor thinking levels, so the entry is spliced
  into the file mcode rewrites and every other key and comment stays. The
  shape follows magpie's own agent wiring: the anthropic-messages wire at
  the gateway root, a flat model key (`/` as `~`) because a SubAgent model
  may hold one slash only, `compat.allowEmptySignature` for the empty
  signature the gateway leaves on a non-Claude thinking block, and a
  `minimax-code` User-Agent. `defaultModel` moves only when it already
  names magpie. This refresh writes a secret into a tool config: mcode has
  no environment-variable key that survives its own rewriting, so `apiKey`
  carries the deployed `MAGPIE_API_KEY`. Per-model state mcode writes in
  that entry (a model switched off, an effort picked) is rebuilt from the
  gateway on the next deploy; reopen this if that bites.
- `refresh_minimax_catalog` moves `defaultModel` only when the model is gone
  from the gateway, and then to the pick recorded in `local.toml`, not to a
  model the user never chose. A moved default also drops mcode's
  `defaultModelContextWindow`, `defaultModelThinking` and
  `defaultModelVariant`, so the next start re-derives them from the new
  model's entry instead of carrying the old variant.
- No refresh step drives the `magpie` CLI. Model facts come from the gateway
  endpoints; the CLI is not a deploy dependency.
- The refresh steps warn and keep the previous artifact when they fail. Route,
  format, and normalization details live in the script comments.
- Runtime artifacts are deploy-time files under `$XDG_RUNTIME_DIR/dotter/`:
  prefer writing one there from `.dotter/pre_deploy.sh` when several templates
  need the same derived value, and treat it as disposable. Templates may read
  it with `command_output`, but it must not be committed back into repo-managed
  config.
- `fx/fx/settings.json` takes its model catalog from `fx_model_catalog.py`,
  which only that template needs, so it runs from `command_output` instead of a
  pre-deploy artifact. It maps the gateway's `/v1/models` onto fx's
  `model_metadata` and drops an output limit that is not smaller than the
  context window, because fx rejects the equal pair the gateway reports for the
  Grok families. An unreachable gateway keeps the catalog already in the
  deployed profile. Driving `magpie fx` instead would refresh the same catalog
  but rewrite the whole profile, losing the authored connection.

If a refresh function fails, report the artifact and the command; do not leave a
half-written file that the next deploy will treat as source state.

## Helpers

Rhai helpers live in `.dotter/helpers/` and are registered under `[helpers]` in
`global.toml`. `url_userinfo_escape` escapes credentials embedded in a URL.

## Environment fragments

`environment.d` fragments deploy to `~/.config/environment.d`, and the user
manager reads them in filename order: a later file wins. `agentic-xdg.conf`
sorts before every `<pkg>.conf`, so a package fragment silently overrides it.
Define a variable in exactly one fragment.

A path-valued variable resolves from its XDG base directory
(`${XDG_CONFIG_HOME:-$HOME/.config}`, `${XDG_DATA_HOME:-$HOME/.local/share}`,
`${XDG_CACHE_HOME:-$HOME/.cache}`, `${XDG_STATE_HOME:-$HOME/.local/state}`,
`${XDG_BIN_HOME:-$HOME/.local/bin}`) and starts from `$HOME` only for a path
with no base variable (`~/.local/opt`, `~/.nix-profile`). A literal
`$HOME/<base>/...` keeps working on the machine it was written on and diverges
silently wherever the base directory moved. Run
`/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator`
to see the resolved values without restarting the user manager.

## Session services

Graphical-session services are decoupled from the compositor through systemd
targets and drop-ins. Do not branch on `dotter.packages.<compositor>` in a unit.

### Session targets

- Services use `PartOf=` and `After=graphical-session.target`.
- Only a service that needs sway itself (`swayidle`, which calls `swaymsg`)
  belongs to `sway-session.target`; `sway` pulls it in with `Wants=` in the
  target.
- Sway owns the session target lifecycle:
  `sway/sway/config.d/50-autostart.conf` imports the compositor environment,
  starts `sway-session.target`, and `sway/sway/session-stop` stops it when sway
  exits.
- The login wrapper (`/etc/greetd/sway-run`, outside this repo) must not start
  the target, otherwise services start before `WAYLAND_DISPLAY` is imported.

### Service defaults

- A service that starts by default carries no `[Install]`. Its package ships
  `systemd/user/<target>.d/10-<unit>.conf` containing `[Unit] Wants=<unit>`, so
  selecting the package enables the service and removing it disables the
  service. Disable it on one machine with `systemctl --user mask`.
- A service that must stay opt-in keeps `[Install]` and ships no drop-in; enable
  it per machine with `systemctl --user enable`.
- A default socket-activated service brings its socket up through
  `sockets.target.d/`, and its daemon through `default.target.d/` only when the
  daemon must run before the first connection. An opt-in socket keeps
  `[Install]` like any opt-in service (`starlight-trans.socket`).
- Units deploy as rendered files, not symlinks; see
  [`config.md#systemd-user-units`](config.md#systemd-user-units).

### Extensions

Extensions point from the plugin to the host through the host's drop-in
directory: `sway/config.d/` for sway snippets (keybindings live with the package
that owns the tool) and `voxtype/output-hook.d/` for executables that voxtype
runs around typing, via `voxtype/output-hook pre|post`. The host never names its
plugins. The plugin gates its extension on the host package
(`if = 'dotter.packages.<host>'`), so a machine without the host deploys none.
