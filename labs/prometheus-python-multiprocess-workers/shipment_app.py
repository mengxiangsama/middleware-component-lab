"""Import only after setting PROMETHEUS_MULTIPROC_DIR."""
from prometheus_client import CollectorRegistry, Counter, Gauge, make_wsgi_app, multiprocess

started = Counter("shipment_started", "Attempts started", registry=None)
succeeded = Counter("shipment_success", "Successful attempts", registry=None)
failed = Counter("shipment_failure", "Explicit failures", registry=None)
active = Gauge("shipment_jobs_inflight", "Attempts in living workers",
               multiprocess_mode="livesum", registry=None)

registry = CollectorRegistry()
multiprocess.MultiProcessCollector(registry)
metrics = make_wsgi_app(registry)


def handle(operation):
    """The operation returns normally on success and raises on failure."""
    started.inc()
    with active.track_inprogress():
        try:
            result = operation()
        except Exception:
            failed.inc()
            raise
        succeeded.inc()
        return result
