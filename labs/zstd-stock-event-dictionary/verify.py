"""Train on historical synthetic events, then compress only a disjoint holdout."""
import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest


def zstd(*args, data=None, check=True):
    return subprocess.run(["zstd", "-q", "-T1", *map(str, args)], input=data,
                          capture_output=True, timeout=20, check=check)


def event(number, rng):
    row = {
        "eventType": "WAREHOUSE_STOCK_QUANTITY_CHANGED",
        "inventoryEventVersion": 3,
        "eventId": f"warehouse-inventory-{number:08d}",
        "merchantWarehouseCode": rng.choice(["HANGZHOU-NORTH", "SHANGHAI-PUDONG", "NINGBO-PORT"]),
        "merchantProductSku": f"SKU-{rng.randrange(10000, 99999)}",
        "newAvailableQuantity": rng.randrange(5, 5000),
        "changeReason": rng.choice(["ORDER_PAID", "ORDER_CANCELLED", "INVENTORY_RECONCILED"]),
        "sourceService": "WAREHOUSE_STOCK_LEDGER",
    }
    return json.dumps(row, separators=(",", ":")).encode() + b"\n"


def train(root, label, seed, dict_id):
    samples = root / label
    samples.mkdir()
    rng = random.Random(seed)
    files = []
    for i in range(180):
        path = samples / f"{i:03}.json"
        path.write_bytes(event(seed * 1000 + i, rng))
        files.append(path)
    dictionary = root / f"{label}.dict"
    zstd("--train", "--maxdict=4096", f"--dictID={dict_id}", "-o", dictionary, *files)
    return dictionary


class StockDictionaryTest(unittest.TestCase):
    def test_holdout_frames_require_matching_dictionary(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            first = train(root, "history-v1", 11, 49011)
            second = train(root, "history-v2", 12, 49012)
            rng = random.Random(37)
            plain_size = ordinary_size = dictionary_size = 0
            for i in range(48):
                plain = event(37000 + i, rng)
                ordinary = zstd("-3", "-c", data=plain).stdout
                encoded = zstd("-3", "-D", first, "-c", data=plain).stdout
                self.assertEqual(zstd("-d", "-c", data=ordinary).stdout, plain)
                self.assertEqual(zstd("-d", "-D", first, "-c", data=encoded).stdout, plain)
                plain_size += len(plain)
                ordinary_size += len(ordinary)
                dictionary_size += len(encoded)
                if i == 0:
                    for flags in ([], ["-D", second]):
                        failure = zstd("-d", "-c", *flags, data=encoded, check=False)
                        self.assertNotEqual(failure.returncode, 0)
                        self.assertEqual(failure.stdout, b"")
            new_event = event(38000, random.Random(38))
            new_frame = zstd("-3", "-D", second, "-c", data=new_event).stdout
            self.assertEqual(zstd("-d", "-D", second, "-c", data=new_frame).stdout, new_event)
            wrong_version = zstd("-d", "-D", first, "-c", data=new_frame, check=False)
            self.assertNotEqual(wrong_version.returncode, 0)
            self.assertEqual(wrong_version.stdout, b"")
            cost = first.stat().st_size
            self.assertLess(dictionary_size + cost, ordinary_size)
            print(f"48 held-out frames: raw={plain_size}, plain-zstd={ordinary_size}, "
                  f"dictionary-frames={dictionary_size}, dictionary={cost}, "
                  f"frames-plus-dictionary={dictionary_size + cost} bytes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
