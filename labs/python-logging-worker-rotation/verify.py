import json
import logging
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
import multiprocessing as mp
from pathlib import Path
import tempfile
import unittest

WORKERS = ("HZ-01", "NB-01")
RECORDS = 20


def publish_logs(queue, warehouse):
    logger = logging.getLogger("shipment")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = QueueHandler(queue)
    logger.addHandler(handler)
    try:
        for index in range(RECORDS):
            logger.info(json.dumps({
                "warehouse": warehouse,
                "requestId": f"{warehouse}-{index:03}",
                "sequence": index,
                "status": "dispatched",
            }, separators=(",", ":")))
    finally:
        logger.removeHandler(handler)
        handler.close()
        queue.close()
        queue.join_thread()


def write_rotating(path):
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    handler = RotatingFileHandler(path, encoding="utf-8", maxBytes=420, backupCount=16)
    handler.setFormatter(logging.Formatter("%(message)s"))
    listener = QueueListener(queue, handler)
    workers = []
    listener.start()
    try:
        for wh in WORKERS:
            process = ctx.Process(target=publish_logs, args=(queue, wh), name=f"warehouse-{wh}")
            process.start()
            workers.append(process)
        for process in workers:
            process.join(timeout=5)
            if process.exitcode != 0:
                raise AssertionError(f"{process.name} exit={process.exitcode}")
    finally:
        for process in workers:
            if process.is_alive():
                process.terminate()
                process.join(timeout=3)
            if process.is_alive():
                process.kill()
                process.join(timeout=3)
            process.close()
        listener.stop()
        handler.close()
        queue.close()
        queue.join_thread()


class WarehouseHistoryTest(unittest.TestCase):
    def test_all_worker_records_remain_after_normal_exit_and_rotation(self):
        with tempfile.TemporaryDirectory() as root:
            active = Path(root) / "shipments.jsonl"
            write_rotating(active)
            archived = sorted(active.parent.glob("shipments.jsonl.*"),
                              key=lambda path: int(path.suffix[1:]), reverse=True)
            self.assertTrue(archived, "rotation was not exercised")
            replay = []
            for source in [*archived, active]:
                replay.extend(json.loads(line) for line in source.read_text().splitlines())
            self.assertEqual(len(replay), len(WORKERS) * RECORDS)
            expected = {f"{wh}-{i:03}" for wh in WORKERS for i in range(RECORDS)}
            self.assertEqual({record["requestId"] for record in replay}, expected)
            for wh in WORKERS:
                self.assertEqual([r["sequence"] for r in replay if r["warehouse"] == wh],
                                 list(range(RECORDS)))
            self.assertTrue(all(record["status"] == "dispatched" for record in replay))
            print(f"{len(replay)} records replayed from {len(archived) + 1} files; no missing or duplicate IDs")


if __name__ == "__main__":
    unittest.main(verbosity=2)
