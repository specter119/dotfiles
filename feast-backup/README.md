# feast-backup

Daily copy of the Feast features bucket into a host directory that OneDrive
already syncs. The `feast-backup` Dotter package maps `containers/systemd/` and
`systemd/user/` to the units and `feast-backup/` to `~/.config/feast-backup` as a
real file (not a symlink), because the container bind-mounts the script.

## Cross-repo dependency

The stack stays in the `quadlet-homelab` repo. This package owns only the host
copy job and renders against that repo's `feast.network`, `silo.service`,
`feast-s3-init.service`, and its `feast-s3-access-key` / `feast-s3-secret-key`
secrets. Silo supplies `mcli`.

## Variables

`feast_backup.dir` names a private path, so it lives only in `local.toml`; the
tracked default is empty and every mapping is gated on it, so a machine without
a value deploys nothing.

## Mount

The destination uses a quoted `PodmanArgs=--mount` instead of `Volume=`, which
Quadlet expands into `RequiresMountsFor=` and splits on the spaces these paths
usually contain. `[Unit]` therefore carries its own quoted `RequiresMountsFor=`.

## Enable and restore

```sh
systemctl --user enable --now feast-backup.timer
```

Restore by mirroring back from a one-off container, after
`systemctl --user start feast-s3-init.service` has created the bucket and
credentials. The endpoint must stay `http://silo:9000`: registry metadata stores
the absolute endpoint, so another name breaks restores.

```sh
podman run --rm --network systemd-feast \
  --mount "type=bind,source=<dir>,destination=/backup,ro" \
  --secret feast-s3-access-key,type=env,target=AWS_ACCESS_KEY_ID \
  --secret feast-s3-secret-key,type=env,target=AWS_SECRET_ACCESS_KEY \
  --entrypoint /bin/sh docker.io/pgsty/silo:RELEASE.2026-09-16T00-00-00Z -c \
  'mcli alias set dst http://silo:9000 "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" &&
   mcli mirror --overwrite --remove /backup/features dst/features'
```

`--remove` propagates bucket deletions; history is OneDrive's recycle bin and
version history, not generations kept here.
