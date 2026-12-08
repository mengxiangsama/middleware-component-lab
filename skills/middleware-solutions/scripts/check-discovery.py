#!/usr/bin/env python3
"""Check local Codex discovery only: no login, model turn, or project edits."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

SOURCE = Path(__file__).resolve().parents[1]
ROOT = SOURCE.parents[1]
NAME = SOURCE.name


def discover(codex, home):
    env = dict(os.environ, CODEX_HOME=home)
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(name, None)
    with subprocess.Popen([codex, "app-server", "--listen", "stdio://"],
                          cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True,
                          env=env) as process:
        inbox = Queue()

        def read():
            with closing(process.stdout):
                for line in process.stdout:
                    inbox.put(line)
            inbox.put(None)

        def send(payload):
            process.stdin.write(json.dumps(payload) + "\n")
            process.stdin.flush()

        def receive(request_id):
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    line = inbox.get(timeout=max(0.01, end - time.monotonic()))
                except Empty:
                    break
                if line is None:
                    raise RuntimeError("Codex app-server closed before returning discovery results")
                message = json.loads(line)
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(message["error"].get("message"))
                    return message["result"]
            raise TimeoutError("Codex app-server discovery timed out")

        Thread(target=read, daemon=True).start()
        try:
            send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "clientInfo": {"name": "handbook_discovery", "title": "Handbook discovery", "version": "1"}
            }})
            receive(1)
            send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
            send({"jsonrpc": "2.0", "id": 2, "method": "skills/list",
                  "params": {"cwds": [str(ROOT)], "forceReload": True}})
            return [skill for group in receive(2)["data"] for skill in group["skills"]
                    if skill["name"] == NAME]
        finally:
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-missing", action="store_true", help="negative control before installing the project Skill")
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex:
        print("Codex CLI was not found on PATH.", file=sys.stderr)
        return 1
    try:
        with TemporaryDirectory(prefix="handbook-discovery-") as home:
            skills = discover(codex, home)
        if args.expect_missing:
            if skills:
                raise ValueError("Expected no installed project Skill, but Codex discovered one.")
        else:
            if len(skills) != 1 or not skills[0]["enabled"] or skills[0]["scope"] != "repo":
                raise ValueError("Expected one enabled project Skill. Install it using the repository README.")
            manifest = Path(skills[0]["path"]).resolve()
            if not manifest.is_relative_to(ROOT) or manifest.read_bytes() != (SOURCE / "SKILL.md").read_bytes():
                raise ValueError("The discovered project Skill is not the current repository copy.")
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"PASS: native Codex project discovery {'absent' if args.expect_missing else 'enabled'}; no model turn.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
