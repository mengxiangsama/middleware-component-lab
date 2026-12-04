"""Verify detached signatures on small, isolated supplier CSV fixtures."""
import csv
import io
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ORIGINAL = b"shipment_id,units\r\n000123-1,2\r\n000124-1,5\r\n"


def openssl(*arguments):
    return subprocess.run(["openssl", *map(str, arguments)], timeout=8,
                          capture_output=True, check=False)


def checked(*arguments):
    result = openssl(*arguments)
    result.check_returncode()
    return result.stdout


def import_file(source, signature, trusted_pub):
    # Use immutable captured bytes throughout; don't reopen an incoming path after verify.
    with source.open("rb") as incoming, signature.open("rb") as sidecar:
        data = incoming.read(4_097)
        sig = sidecar.read(65)
    if len(data) > 4_096 or len(sig) != 64:
        return None
    with TemporaryDirectory(prefix="stock-csv-snapshot-") as copy_directory:
        copy = Path(copy_directory)
        staged = copy / "incoming.csv"
        signed = copy / "incoming.sig"
        staged.write_bytes(data)
        signed.write_bytes(sig)
        result = openssl("pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", trusted_pub,
                         "-in", staged, "-sigfile", signed)
        if result.returncode:
            return None
    with io.StringIO(data.decode("utf-8"), newline="") as raw:
        return [(row["shipment_id"], int(row["units"])) for row in csv.DictReader(raw)]


def main():
    with TemporaryDirectory(prefix="stock-csv-signature-") as directory:
        root = Path(directory)
        files = root / "delivery.csv"
        sig = root / "delivery.sig"
        files.write_bytes(ORIGINAL)

        def pair(label):
            private, public = root / f"{label}.private.pem", root / f"{label}.public.pem"
            checked("genpkey", "-algorithm", "ED25519", "-out", private)
            checked("pkey", "-in", private, "-pubout", "-out", public)
            return private, public

        supplier, trusted = pair("supplier-test")
        _, other_public = pair("other-test")
        checked("pkeyutl", "-sign", "-rawin", "-inkey", supplier, "-in", files, "-out", sig)

        receipts = []
        accepted = import_file(files, sig, trusted)
        assert accepted == [("000123-1", 2), ("000124-1", 5)], accepted
        receipts.extend(accepted)
        assert import_file(files, sig, other_public) is None
        files.write_bytes(ORIGINAL.replace(b",2\r\n", b",9\r\n"))
        assert import_file(files, sig, trusted) is None
        files.write_bytes(ORIGINAL.replace(b"\r\n", b"\n"))
        assert import_file(files, sig, trusted) is None
        files.write_bytes(ORIGINAL)
        sig.write_bytes(sig.read_bytes()[:-1])
        assert import_file(files, sig, trusted) is None
        assert len(receipts) == 2 and sum(n for _, n in receipts) == 7
    assert not root.exists()
    print("verified bytes: 2 receipts/7 units; wrong key, edited quantity, newline change and truncated signature rejected")


if __name__ == "__main__":
    main()
