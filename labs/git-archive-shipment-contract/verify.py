"""Verify the file list and bytes from a temporary repository's release tar."""
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

WANTED = {
    "contract/README.txt": b"Shipment contract v1\n",
    "contract/schema.json": b'{"tracking_number":"string"}\n',
    "contract/example.csv": b"tracking_number,quantity\n000021,2\n",
}
INTERNAL = "contract/review/smoke.csv"


def main():
    with tempfile.TemporaryDirectory(prefix="shipment-archive-") as directory:
        repo = Path(directory)
        config = {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Lab", "GIT_AUTHOR_EMAIL": "lab@example.invalid",
            "GIT_COMMITTER_NAME": "Lab", "GIT_COMMITTER_EMAIL": "lab@example.invalid",
        }
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(config)

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=repo, env=env, timeout=10)

        def files_at(ref):
            tar = git("archive", "--format=tar", "--prefix=partner-v1/", ref, "--", "contract/")
            with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as archive:
                contents = {}
                for member in archive:
                    if member.isdir():
                        continue
                    assert member.isfile() and member.name.startswith("partner-v1/"), member
                    path = member.name.removeprefix("partner-v1/")
                    assert path not in contents, path
                    contents[path] = archive.extractfile(member).read()
                return contents

        def check_rejected(label, contents):
            assert contents == {**WANTED, INTERNAL: b"synthetic-internal-review\n"}, contents
            assert contents.keys() - WANTED.keys() == {INTERNAL}
            print(f"{label}: blocked, extra file={INTERNAL}")

        print(git("--version").decode().strip())
        git("init", "--quiet", "--initial-branch=main", "--template=")
        for path, content in {**WANTED, INTERNAL: b"synthetic-internal-review\n"}.items():
            target = repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        git("add", "--", "contract")
        git("commit", "--quiet", "-m", "add prototype contract")
        git("tag", "prototype")
        check_rejected("prototype", files_at("prototype"))

        # A worktree-only change is not a release decision for an explicit ref.
        (repo / ".gitattributes").write_text("/contract/review export-ignore\n", encoding="utf-8")
        check_rejected("uncommitted attributes, archive HEAD", files_at("HEAD"))
        git("add", "--", ".gitattributes")
        git("commit", "--quiet", "-m", "exclude internal review fixture from archive")
        git("tag", "partner-v1")
        assert files_at("partner-v1") == WANTED
        assert INTERNAL.encode() in git("ls-tree", "-r", "--name-only", "partner-v1")
        print("partner-v1: accepted, three exact files, tracking ID 000021")
        check_rejected("original tag after committing rules", files_at("prototype"))
        print("PASS")


if __name__ == "__main__":
    main()
