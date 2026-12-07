import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update({
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Lab",
    "GIT_AUTHOR_EMAIL": "lab@example.invalid",
    "GIT_COMMITTER_NAME": "Lab",
    "GIT_COMMITTER_EMAIL": "lab@example.invalid",
})


def run(place, *arguments, status=0):
    result = subprocess.run(["git", *arguments], cwd=place, env=GIT_ENV, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False)
    assert result.returncode == status, (arguments, result)
    return result.stdout.strip()


def fixture(repo):
    run(repo, "init", "--quiet", "--initial-branch=main", "--template=")
    manifest = repo / "shipment-release.txt"

    def version(value):
        manifest.write_text(f"schema_revision={value}\n")
        run(repo, "add", "--", manifest.name)
        run(repo, "commit", "--quiet", "-m", f"shipment schema revision {value}")

    version(1)
    run(repo, "tag", "deployed")
    deployed = run(repo, "rev-parse", "deployed")
    run(repo, "switch", "--quiet", "-c", "preview")
    version(99)
    run(repo, "tag", "not-deployed")
    run(repo, "switch", "--quiet", "main")
    version(2)
    version(3)
    return deployed


def main():
    with TemporaryDirectory(prefix="shipment-history-") as directory:
        root = Path(directory)
        remote, worker = root / "origin", root / "worker"
        remote.mkdir()
        print(run(root, "--version"))
        old = fixture(remote)
        run(root, "clone", "--quiet", "--no-tags", "--branch", "main",
            "--depth=1", remote.as_uri(), str(worker))
        candidate = run(worker, "rev-parse", "HEAD")
        assert run(worker, "rev-parse", "--is-shallow-repository") == "true"
        run(worker, "merge-base", "--is-ancestor", old, candidate, status=128)
        print("shallow without deployed commit: status 128, history unavailable")

        # Having both objects is not proof that the walk between them is complete.
        run(worker, "fetch", "--quiet", "--depth=1", "origin",
            "refs/tags/deployed:refs/tags/deployed")
        assert run(worker, "rev-parse", "deployed^{commit}") == old
        run(worker, "merge-base", "--is-ancestor", old, candidate, status=1)
        print("both objects present, shallow walk still returns 1 for the true ancestor")

        run(worker, "fetch", "--quiet", "--unshallow", "origin", "refs/heads/main")
        assert run(worker, "rev-parse", "--is-shallow-repository") == "false"
        assert run(worker, "rev-parse", "HEAD") == candidate
        run(worker, "merge-base", "--is-ancestor", old, candidate)
        print("complete main history: status 0, deployed is an ancestor")
        run(worker, "fetch", "--quiet", "origin", "refs/tags/not-deployed:refs/tags/not-deployed")
        side = run(worker, "rev-parse", "not-deployed^{commit}")
        run(worker, "merge-base", "--is-ancestor", side, candidate, status=1)
        print("side branch with full history: status 1, not an ancestor")
        assert run(worker, "show", f"{old}:shipment-release.txt") == "schema_revision=1"
        assert run(worker, "show", f"{candidate}:shipment-release.txt") == "schema_revision=3"
    print("PASS")


if __name__ == "__main__":
    main()
