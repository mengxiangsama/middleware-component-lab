#!/usr/bin/env python3
import logging
from logging.handlers import QueueHandler, QueueListener
from queue import Full, Queue
from threading import Event

class Sink(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []
        self.ready = Event()

    def emit(self, record):
        self.records.append(record.getMessage())
        self.ready.set()

class CountOverload(QueueHandler):
    # Logging's handler lock already serializes emit calls on this instance.
    def __init__(self, queue):
        super().__init__(queue)
        self.dropped = 0

    def enqueue(self, record):
        try:
            super().enqueue(record)
        except Full:
            # For the example only: an in-process counter, never logged back to this queue.
            self.dropped += 1

def exercise(handler_class):
    queue = Queue(maxsize=1)
    handler = handler_class(queue)
    sink = Sink()
    logger = logging.Logger("warehouse-lab")
    logger.addHandler(handler)
    listener = QueueListener(queue, sink)
    completed = []
    for shipment in ("000042", "000043"):
        # The business state commits independently of the log line.
        completed.append(shipment)
        logger.info("shipped %s", shipment)
    assert queue.qsize() == 1  # deterministic overload: listener not started yet
    listener.start()
    try:
        assert sink.ready.wait(4)
    finally:
        listener.stop()  # sink has taken the item; no producers remain
        handler.close()
        sink.close()
    assert completed == ["000042", "000043"] and sink.records == ["shipped 000042"]
    return completed, sink.records, getattr(handler, "dropped", None)

old = logging.raiseExceptions
try:
    logging.raiseExceptions = False
    plain = exercise(QueueHandler)
    observed = exercise(CountOverload)
finally:
    logging.raiseExceptions = old

assert plain[2] is None and observed[2] == 1
print(f"default: business={plain[0]}, sink_log={plain[1]}, no_counter; "
      f"counted: business={observed[0]}, sink_log={observed[1]}, drops={observed[2]}")
