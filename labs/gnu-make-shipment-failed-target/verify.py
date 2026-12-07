from pathlib import Path
import os
import subprocess
import tempfile

HEADER = "tracking,units\n"
OLD = HEADER + "000006,1\n"
PARTIAL = HEADER + "000021,2\n"
COMPLETE = PARTIAL + "000042,5\n"
DIRECT = """report.csv: source.tsv
	@printf 'tracking,units\\n000021,2\\n' > "$@"
	@test "$(COMPLETE)" = yes
	@printf '000042,5\\n' >> "$@"
"""
ATOMIC = """report.csv: source.tsv
	@set -eu; tmp=$$(mktemp ./report.csv.XXXXXX); \\
	trap 'rm -f -- "$$tmp"' EXIT; \\
	printf 'tracking,units\\n000021,2\\n' > "$$tmp"; \\
	test "$(COMPLETE)" = yes; \\
	printf '000042,5\\n' >> "$$tmp"; \\
	mv -- "$$tmp" "$@"
"""


def make(base, success):
    return subprocess.run(["make", "--no-builtin-rules", "--no-builtin-variables",
                           "-f", "Makefile", "report.csv", "COMPLETE=" + ("yes" if success else "no")],
                          cwd=base, capture_output=True, text=True, timeout=5,
                          env={**os.environ, "LC_ALL": "C", "MAKEFLAGS": "", "MFLAGS": ""})


def main():
    print(subprocess.check_output(["make", "--version"], text=True).splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="gnu-make-shipment-") as tmp:
        for mode, mkfile in (("default", DIRECT), ("delete", ".DELETE_ON_ERROR:\n" + DIRECT),
                             ("atomic", ATOMIC)):
            base = Path(tmp) / mode
            base.mkdir()
            (base / "Makefile").write_text(mkfile, encoding="utf-8")
            source = base / "source.tsv"
            target = base / "report.csv"
            source.write_text("test prerequisite\n", encoding="utf-8")
            target.write_text(OLD, encoding="utf-8")
            os.utime(source, (946684800, 946684800))
            os.utime(target, (915148800, 915148800))
            failure = make(base, False)
            assert failure.returncode == 2, failure.stderr
            if mode == "delete":
                assert not target.exists() and "Deleting file" in failure.stderr
            else:
                assert target.read_text() == (PARTIAL if mode == "default" else OLD)
            assert not list(base.glob("report.csv.*"))
            retry = make(base, True)
            retry.check_returncode()
            if mode == "default":
                assert "up to date" in retry.stdout and target.read_text() == PARTIAL
                print(mode, "failed, then up to date: 2 items")
            else:
                assert target.read_text() == COMPLETE
                print(mode, "failure deleted candidate" if mode == "delete" else "failure kept previous",
                      "; retry generated complete 7 items")


if __name__ == "__main__":
    main()
