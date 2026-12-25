#!/usr/bin/env python3
"""Print the environment a desktop MCP server needs, as a JSON object.

A stdio MCP client passes only HOME, LOGNAME, PATH, SHELL, TERM and USER, so
a desktop driver would see no display. Unset variables are left out.
"""

import json
import os
import sys

VARIABLES = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR")


def main() -> int:
    env = {name: os.environ[name] for name in VARIABLES if os.environ.get(name)}
    json.dump(env, sys.stdout)
    return 0


if __name__ == '__main__':
    main()
