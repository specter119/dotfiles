# wsl-guest

Guest-side WSL2 integration: WSLg display and driver environment, opening Windows
Explorer from Linux, and fish helpers for Windows tooling.

No mapping covers this package root — each source directory has its own target,
so this README and the package layout stay out of every deployed tree.

| Source | Target | Holds |
|---|---|---|
| `config/` | `~/.config` | `environment.d/`, fish options and functions |
| `bin/` | `~/.local/bin` | `wsl-open-explorer` |
| `share/` | `~/.local/share` | the `wsl-open-explorer.desktop` entry |
| `enterprise/` | `~/.config` | gated by `dotter.packages.enterprise-artifact` |

## Opening directories in Explorer

`wsl-open-explorer.desktop` declares the MIME types; `bin/wsl-open-explorer`
carries the command, because xdg-open word-splits the `Exec` line without quote
parsing.

`~/.config/mimeapps.list` is **not** tracked. It is per-machine state, not
config: every installed app that registers a scheme handler appends its own
default (`cc-switch`, `tldraw-offline`, cindy, an IDE, a browser), and
`xdg-mime default` rewrites the file in place, which replaces Dotter's symlink
with a real file. Tracking it means a conflict on every machine whose app set
differs, and a repo copy that is wrong everywhere but one host.

The entries worth recreating are the three that route directories into Explorer:

```sh
xdg-mime default wsl-open-explorer.desktop inode/directory
xdg-mime default wsl-open-explorer.desktop application/x-directory
xdg-mime default wsl-open-explorer.desktop x-scheme-handler/file
```

A live file after those three plus two app-registered handlers looks like this —
the first three lines are ours, the rest belong to whatever is installed:

```ini
[Default Applications]
inode/directory=wsl-open-explorer.desktop
application/x-directory=wsl-open-explorer.desktop
x-scheme-handler/file=wsl-open-explorer.desktop
x-scheme-handler/some-app=some-app-handler.desktop

[Added Associations]
```

Tool-written state is covered in `docs/maintenance/live-state.md`.

## Environment

`config/environment.d/wslg.conf` pins `MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA`:
mesa d3d12 otherwise selects the integrated adapter, whose Windows driver fails
allocations under WSL, and the pin falls back to the default when no NVIDIA
adapter matches.

It also forces `GDK_BACKEND=x11` with `DISPLAY=:0`. WSLg serves both Wayland
(its weston) and X11 (Xwayland on `:0`), but `systemd --user` never inherits
the `DISPLAY` that WSLg hands to interactive sessions. Unpinned, GTK falls back
to the Wayland socket, so a D-Bus activated portal opens on Wayland while the
Electron or Xwayland application that requested it stays on X11; such a dialog
cannot be made transient for its X11 parent and the pending file chooser freezes
its caller with "Failed to associate portal window with parent window".

`config/environment.d/wsl-win-home.conf` renders the Windows home and Scoop paths
through PowerShell at deploy time, so changes on the Windows side need a deploy
to reach the guest.

`enterprise/environment.d/node-system-ca.conf` makes Electron trust the system CA
store, which carries the corporate TLS-inspection root. It deploys only with
`dotter.packages.enterprise-artifact`; see
`docs/maintenance/config.md#enterprise-boundary`.

## Shell

`config/fish/conf.d/00_wsl_user_environment.fish` imports `/etc/profile` and the
`environment.d` generator once per login shell, because `wsl.exe` login shells
skip `pam_systemd`. `config/fish/functions/scoop.fish` and `shovel.fish` call the
extensionless Windows shims by absolute path, which fish 4 cannot resolve through
the appended Windows `PATH`.
