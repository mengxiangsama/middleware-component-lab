import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile


def checksum_line(artifact):
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    return f"{digest}  {artifact.name}\n"


def run_cosign(cosign, directory, *arguments, env=None, check=True):
    result = subprocess.run(
        [cosign, "--timeout", "10s", *arguments],
        cwd=directory,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"cosign {arguments[0]} failed: {result.stderr.strip()}")
    return result


def verify(cosign):
    with tempfile.TemporaryDirectory(prefix="cosign-release-manifest-") as temporary:
        directory = Path(temporary)
        artifact = directory / "shipment-tracking.txt"
        manifest = directory / "SHA256SUMS"
        artifact.write_text("shipment-tracking demo release\n", encoding="utf-8")
        manifest.write_text(checksum_line(artifact), encoding="utf-8")

        # No default or external Sigstore services are added to this local signing config.
        run_cosign(cosign, directory, "signing-config", "create", "--out", "signing-config.json")
        key_env = {**os.environ, "COSIGN_PASSWORD": secrets.token_urlsafe(32)}
        run_cosign(cosign, directory, "generate-key-pair", "--output-key-prefix", "release", env=key_env)
        run_cosign(
            cosign, directory, "sign-blob",
            "--key", "release.key",
            "--signing-config", "signing-config.json",
            "--bundle", "release.sigstore.json",
            manifest.name,
            env=key_env,
        )
        (directory / "release.key").unlink()

        bundle = json.loads((directory / "release.sigstore.json").read_text(encoding="utf-8"))
        material = bundle["verificationMaterial"]
        if "publicKey" not in material or material.get("tlogEntries") or material.get("timestampVerificationData"):
            raise AssertionError("Expected a public-key bundle without transparency entries or timestamps")

        verify_options = ("verify-blob", "--key", "release.pub", "--bundle", "release.sigstore.json",
                          "--insecure-ignore-tlog")
        run_cosign(cosign, directory, *verify_options, manifest.name)
        signed_checksum = manifest.read_text(encoding="utf-8")
        if checksum_line(artifact) != signed_checksum:
            raise AssertionError("The original artifact must match the signed checksum")
        print("Original manifest: signature valid; original artifact: SHA-256 matches")

        artifact.write_text("modified demo release\n", encoding="utf-8")
        modified_checksum = checksum_line(artifact)
        if modified_checksum == signed_checksum:
            raise AssertionError("The modified artifact must fail the published SHA-256 check")
        print("Modified artifact: SHA-256 mismatch")

        modified_manifest = directory / "SHA256SUMS.modified"
        modified_manifest.write_text(modified_checksum, encoding="utf-8")
        rejected = run_cosign(cosign, directory, *verify_options, modified_manifest.name, check=False)
        if rejected.returncode != 1 or "invalid signature" not in rejected.stderr:
            raise AssertionError(f"Expected an invalid-signature error, got {rejected.returncode}: {rejected.stderr}")
        print("Modified manifest: invalid signature (Cosign exit code 1)")


if __name__ == "__main__":
    executable = shutil.which(sys.argv[1] if len(sys.argv) > 1 else "cosign")
    if executable is None:
        raise SystemExit("Install Cosign or pass its executable path.")
    verify(str(Path(executable).resolve()))
