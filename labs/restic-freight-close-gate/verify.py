"""Verify that a stored Restic snapshot is not by itself a closed month."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import subprocess
from tempfile import TemporaryDirectory


def verify(executable, root):
    source = root / "closed-export"
    source.mkdir()
    report = source / "freight.csv"
    detail = source / "receipts.csv"
    closed = root / "approved.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESTIC_")}
    env.update(RESTIC_PASSWORD=token_urlsafe(24), TZ="UTC")

    def run(*args, want=None):
        p = subprocess.run([executable, "--repo", str(root / "repo"), "--no-cache", *args],
                           env=env, capture_output=True, text=True, timeout=40)
        if want is not None and p.returncode != want:
            raise AssertionError((args, want, p.returncode, p.stdout, p.stderr))
        return p

    def digest(contents):
        return sha256(contents).hexdigest()

    def payload(cents):
        return {
            report.name: f"shipment,cents\nS-101,{cents}\n".encode(),
            detail.name: f"shipment,reference\nS-101,R-{cents}\n".encode(),
        }

    def freeze(cents):
        files = payload(cents)
        for name, data in files.items():
            (source / name).write_bytes(data)
        # In an application, derive this independently from the frozen export,
        # not from whatever a failed backup happened to contain.
        return {name: digest(data) for name, data in files.items()}

    def backup(hour):
        p = run("backup", "--json", "--time", f"2026-12-01 {hour:02}:00:00",
                "--host", "warehouse-fixture", "--tag", "freight-close", str(source))
        summaries = [m for m in map(json.loads, p.stdout.splitlines())
                     if m.get("message_type") == "summary"]
        return p.returncode, summaries[0]["snapshot_id"] if len(summaries) == 1 else None

    def restore(identifier, target):
        args = ["--tag", "freight-close"] if identifier == "latest" else []
        run("restore", f"{identifier}:{source}", "--target", str(target), *args, want=0)

    def promote(candidate, expected, label):
        status, snapshot_id = candidate
        if status != 0 or not snapshot_id:
            return False
        # A label identifies a check, never a directory safe to reuse.
        with TemporaryDirectory(prefix=label + "-", dir=root) as fresh:
            target = Path(fresh)
            restore(snapshot_id, target)
            actual = {p.name: digest(p.read_bytes()) for p in target.iterdir() if p.is_file()}
            if set(p.name for p in target.iterdir()) != set(expected) or actual != expected:
                return False
        pending = root / "approved.tmp"
        pending.write_text(json.dumps({"snapshot_id": snapshot_id, "sha256": expected}))
        pending.replace(closed)
        return True

    if os.geteuid() == 0:
        raise SystemExit("Run as an ordinary user; the unreadable-input control requires it.")
    run("init", want=0)
    previous = freeze(1120)
    original = backup(9)
    assert promote(original, previous, "verify-original")
    prior = closed.read_bytes()

    current = freeze(1345)
    detail.chmod(0)
    try:
        try:
            detail.read_bytes()
        except PermissionError:
            pass
        else:
            raise AssertionError("test input was still readable")
        partial = backup(10)
    finally:
        detail.chmod(0o600)
    assert partial[0] == 3 and partial[1], partial
    latest = root / "naive-latest"
    restore("latest", latest)
    assert (latest / report.name).read_bytes() == payload(1345)[report.name]
    assert not (latest / detail.name).exists()
    run("check", "--read-data", want=0)
    assert not promote(partial, current, "deny-exit-3")
    assert closed.read_bytes() == prior
    print("exit 3 saved a snapshot; latest restores 1345 without receipts, repository check passes")

    # A readable but incomplete directory can exit zero: both checks matter.
    detail.unlink()
    incomplete = backup(11)
    assert incomplete[0] == 0 and incomplete[1], incomplete
    assert not promote(incomplete, current, "deny-missing")
    assert closed.read_bytes() == prior
    print("exit 0 with missing receipts fails the restored manifest; approved 1120 stays")

    assert freeze(1345) == current
    corrected = backup(12)
    assert promote(corrected, current, "verify-corrected")
    assert json.loads(closed.read_text()) == {"snapshot_id": corrected[1], "sha256": current}
    old = root / "official-old"
    restore(original[1], old)
    assert {p.name: p.read_bytes() for p in old.iterdir()} == payload(1120)
    print("fixed retry approves 1345 with both files; exact former ID still restores 1120")

    # A previous attempt restored a complete copy into this working directory.
    # Reusing it for a second snapshot can hide the missing receipt.
    reused = root / "month-retry"
    restore(corrected[1], reused)
    restore(incomplete[1], reused)
    assert {p.name: digest(p.read_bytes()) for p in reused.iterdir()} == current
    print("overlay: incomplete snapshot plus stale receipt matches both expected hashes")

    approved = closed.read_bytes()
    assert not promote(incomplete, current, "month-retry"), "stale receipt masked missing file"
    assert closed.read_bytes() == approved
    assert (reused / detail.name).read_bytes() == payload(1345)[detail.name]
    assert promote(corrected, current, "month-retry")
    assert closed.read_bytes() == approved
    print("isolated retry: rejected incomplete ID; complete replay kept the same approval")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    parser = argparse.ArgumentParser()
    parser.add_argument("restic", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="mcl-restic-freight-close-") as root:
        verify(str(args.restic.resolve(strict=True)), Path(root).resolve())
