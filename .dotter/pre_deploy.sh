#!/bin/sh

# Refuse to deploy without Windows interop. wsl-win-home renders $env:USERPROFILE
# and $env:SCOOP through powershell.exe, and Dotter turns a failed command_output
# into an empty string. environment.d rejects an empty assignment, so systemd
# drops that line and the session silently loses the variable.
if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
	if ! command -v powershell.exe >/dev/null 2>&1; then
		echo "pre_deploy: powershell.exe is not on PATH, so Windows interop is off." >&2
		echo "pre_deploy: refusing to deploy, wsl-win-home.conf would render empty values." >&2
		exit 1
	fi
	for win_var in USERPROFILE SCOOP; do
		value=$(powershell.exe -NoProfile -NonInteractive -Command "\$env:${win_var}" 2>/dev/null | tr -d '\r\n')
		if [ -z "$value" ]; then
			echo "pre_deploy: powershell.exe returned no value for \$$win_var." >&2
			echo "pre_deploy: refusing to deploy, wsl-win-home.conf would render empty values." >&2
			exit 1
		fi
	done
fi

# Sync tool-modified live config values into local.toml before templates render.
uv run .dotter/scripts/live_config_reverse_sync.py

# Refresh Bitwarden vault data before any template or post-deploy script reads it.
rbw sync
