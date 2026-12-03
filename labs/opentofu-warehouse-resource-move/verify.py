import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


FIXTURES = Path(__file__).resolve().parent / "fixtures"
OLD = "terraform_data.warehouse_job"
NEW = "terraform_data.warehouse_reconciliation"


def invoke(tofu, workspace, *args):
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("TF_CLI_ARGS")
    }
    environment.update({
        "TF_CLI_CONFIG_FILE": str(workspace / "cli.tfrc"),
        "TF_DATA_DIR": str(workspace / "tofu-data"),
        "TF_IN_AUTOMATION": "1",
        "TF_WORKSPACE": "default",
    })
    result = subprocess.run(
        [tofu, *args], cwd=workspace, env=environment,
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


def plan(tofu, workspace, name):
    invoke(tofu, workspace, "plan", "-input=false", "-no-color", f"-out={name}")
    result = json.loads(invoke(tofu, workspace, "show", "-json", name))
    return result["resource_changes"]


def saved_resource(tofu, workspace):
    state = json.loads(invoke(tofu, workspace, "show", "-json"))
    resource, = state["values"]["root_module"]["resources"]
    return resource


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def verify(tofu, workspace):
    (workspace / "cli.tfrc").touch()
    shutil.copyfile(FIXTURES / "before" / "main.tf", workspace / "main.tf")
    invoke(tofu, workspace, "init", "-input=false", "-no-color")
    invoke(tofu, workspace, "apply", "-input=false", "-no-color", "-auto-approve")
    original = saved_resource(tofu, workspace)
    require(original["address"] == OLD, f"unexpected initial address: {original['address']}")
    print(f"initial state: {OLD}", flush=True)

    shutil.copyfile(FIXTURES / "after" / "main.tf", workspace / "main.tf")
    naive = {
        entry["address"]: entry["change"]["actions"]
        for entry in plan(tofu, workspace, "without-moved.plan")
    }
    require(naive == {OLD: ["delete"], NEW: ["create"]}, f"unexpected rename plan: {naive}")
    print("rename alone: 1 delete + 1 create (plan only)", flush=True)

    shutil.copyfile(FIXTURES / "after" / "moved.tf", workspace / "moved.tf")
    changes = plan(tofu, workspace, "with-moved.plan")
    require(len(changes) == 1, f"unexpected move plan count: {len(changes)}")
    change = changes[0]
    require(
        change.get("previous_address") == OLD
        and change["address"] == NEW
        and change["change"]["actions"] == ["no-op"],
        f"unexpected move plan: {change}",
    )
    print("with moved: no-op action and previous address present", flush=True)

    invoke(tofu, workspace, "apply", "-input=false", "-no-color", "with-moved.plan")
    updated = saved_resource(tofu, workspace)
    require(updated["address"] == NEW, f"unexpected final address: {updated['address']}")
    require(updated["values"] == original["values"], "resource ID or input changed")
    print(f"applied state: {NEW}; ID and input unchanged", flush=True)


def main():
    tofu = shutil.which("tofu")
    if tofu is None:
        raise SystemExit("Install OpenTofu and place tofu on PATH.")

    with TemporaryDirectory(prefix="tofu-warehouse-move-") as temp:
        verify(tofu, Path(temp))


if __name__ == "__main__":
    main()
