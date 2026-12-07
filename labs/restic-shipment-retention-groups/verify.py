"""Preview retention for two report families sharing the same export path."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory


def main(restic):
    restic = str(Path(restic).resolve())
    with TemporaryDirectory(prefix="restic-retention-") as area:
        work = Path(area)
        source = work / "export"
        source.mkdir()
        report = source / "shipment.csv"
        password = work / "password"
        fd = os.open(password, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(secrets.token_hex(24) + "\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("RESTIC_")}
        env.update({"HOME": area, "XDG_CACHE_HOME": area, "TZ": "UTC"})

        def run(*args):
            command = [restic, "--repo", str(work / "repo"), "--no-cache",
                       "--password-file", str(password), *args]
            return subprocess.check_output(command, cwd=work, env=env, text=True, timeout=20)

        print(run("version").strip())
        run("init")
        fixtures = [
            ("daily", "2026-09-01 01:00:00", b"tracking,units\n000021,2\n"),
            ("month-end", "2026-09-30 22:00:00", b"tracking,units\n000021,7\n"),
            ("month-end", "2026-10-31 22:00:00", b"tracking,units\n000021,11\n"),
            ("daily", "2026-11-01 01:00:00", b"tracking,units\n000021,13\n"),
        ]
        ids = []
        for tag, stamp, content in fixtures:
            report.write_bytes(content)
            output = run("backup", "--json", "--host", "fulfillment-lab",
                         "--tag", tag, "--time", stamp, str(source))
            summaries = [row for row in map(json.loads, output.splitlines())
                         if row["message_type"] == "summary"]
            assert len(summaries) == 1, summaries
            ids.append(summaries[0]["snapshot_id"])
        assert len(set(ids)) == 4

        def preview(*args):
            groups = json.loads(run("forget", "--dry-run", "--json", "--keep-last", "1", *args))
            keep = {snap["id"] for group in groups for snap in (group["keep"] or [])}
            remove = {snap["id"] for group in groups for snap in (group["remove"] or [])}
            return keep, remove

        daily1, month1, month2, daily2 = ids
        assert preview() == ({daily2}, {daily1, month1, month2})
        print("default host,paths: keep latest daily; would remove both month-end snapshots")
        assert preview("--group-by", "host,paths,tags") == ({daily2, month2}, {daily1, month1})
        print("host,paths,tags: keep latest daily and latest month-end")
        assert preview("--tag", "month-end") == ({month2}, {month1})
        print("filtered month-end: daily snapshots are outside the preview scope")

        target = work / "restore"
        run("restore", f"{month2}:{source}", "--target", str(target), "--verify")
        assert (target / "shipment.csv").read_bytes() == fixtures[2][2]
        assert report.read_bytes() == fixtures[3][2]
        assert {item["id"] for item in json.loads(run("snapshots", "--json"))} == set(ids)
        print("restored month-end: 11 units; current file: 13 units; all four snapshots remain")
    print("PASS")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify.py /path/to/restic")
    main(sys.argv[1])
