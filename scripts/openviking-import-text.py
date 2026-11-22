"""Import a text file into OpenViking via the server-local ov CLI.

Spawned by web/app/api/consult/[...path]/route.ts brief-upload endpoint:
  .venv-agent/bin/python scripts/openviking-import-text.py --file <tmp> --to <uri>
Prints "URI:<imported root uri>" on success.
"""
import argparse
import json
import os
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--file", required=True)
parser.add_argument("--to", required=True)
args = parser.parse_args()
env = dict(os.environ, LANG="zh_CN.UTF-8")
r = subprocess.run(["ov", "add-resource", args.file, "--to", args.to],
                   capture_output=True, text=True, timeout=120, env=env)
out = (r.stdout or "") + (r.stderr or "")
uri = ""
for line in out.splitlines():
    if line.startswith("root_uri"):
        uri = line.split("root_uri", 1)[1].strip(" :")
if r.returncode == 0 and uri:
    print("URI:" + uri)
    sys.exit(0)
sys.stderr.write(out[-500:])
sys.exit(1)
