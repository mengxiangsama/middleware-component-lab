"""Run the supplier catalog tests with an approved Maven ZIP and a private repo.

Only the middle build downloads plugins and dependencies. Start each build in
a clean project copy with an independent Maven installation and user home.
"""

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from verify import PROP, ROOT, TAG, capture, env_for
from verify_ci import INSTALL

SUPPLIER = ROOT / "labs/jsoup-supplier-catalog"
TEST_CLASS = "io.github.middlewarelab.jsoup.SupplierCatalogTest"


def build(root, archive, phase):
    directory = root / phase
    directory.mkdir()
    env = env_for(directory / "home")
    install = subprocess.run(["sh", str(INSTALL), str(PROP), str(directory), str(archive)],
                             cwd=directory, env=env, timeout=20, text=True, capture_output=True)
    # The installer also writes diagnostics to stderr. Take the path from
    # stdout alone, just as a CI step would.
    assert install.returncode == 0 and len(install.stdout.splitlines()) == 1, "bootstrap failed"
    bin_dir = Path(install.stdout.strip())
    assert bin_dir.is_relative_to(directory)
    mvn = str(bin_dir / "mvn")
    version = capture([mvn, "--version"], cwd=directory, env=env)
    assert version.returncode == 0 and f"Apache Maven {TAG}" in version.stdout

    shutil.copyfile(SUPPLIER / "pom.xml", directory / "pom.xml")
    shutil.copytree(SUPPLIER / "src", directory / "src")
    (directory / "settings.xml").write_text("<settings/>")
    args = [mvn, "-B", "-ntp", "-C", "-s", "settings.xml",
            f"-Dmaven.repo.local={root / 'repository'}"]
    if phase != "prepare":
        args.append("-o")
    result = capture([*args, "clean", "test"], cwd=directory, env=env, timeout=150)
    report = directory / "target/surefire-reports" / f"TEST-{TEST_CLASS}.xml"
    if phase == "empty":
        assert result.returncode != 0 and not report.exists()
        assert "offline mode" in result.stdout and "maven-clean-plugin" in result.stdout
        print(f"empty: Maven {TAG} started; offline clean plugin missing; no test report")
        return
    assert result.returncode == 0 and report.is_file(), f"{phase} build failed"
    suite = ElementTree.parse(report).getroot()
    assert suite.get("name") == TEST_CLASS
    assert [suite.get(key) for key in ("tests", "errors", "failures", "skipped")] == ["2", "0", "0", "0"]
    assert {case.get("name") for case in suite.findall("testcase")} == {
        "extractsOnlyCatalogCardsWithNormalizedNamesAndExactCnyPrices",
        "keepsOnlyAllowedDescriptionMarkupAndHttpsLinks",
    }
    products = next(item.text.strip() for item in suite.iter("system-out")
                    if item.text and item.text.strip().startswith("Catalog products:"))
    assert "CRATE-42" in products and "29.90" in products
    assert "PAD-08" in products and "8.05" in products and "AD-001" not in products
    print(f"{phase}: SupplierCatalogTest 2 passed, 0 skipped; {products}")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run verification without -O or PYTHONOPTIMIZE")
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 -B verify_preloaded.py PATH_TO_APPROVED_ZIP")
    archive = Path(sys.argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix="maven-preloaded-") as tmp:
        for phase in ("empty", "prepare", "offline"):
            build(Path(tmp).resolve(), archive, phase)
