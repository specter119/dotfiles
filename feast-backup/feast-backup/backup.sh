#!/bin/sh
# --remove propagates deletions; history is OneDrive's recycle bin / version history.
set -eu
mcli alias set src http://silo:9000 "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" >/dev/null
mcli mirror --overwrite --remove src/features /backup/features
