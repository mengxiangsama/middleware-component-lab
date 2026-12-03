import threading
import unittest
from datetime import datetime, timedelta, timezone

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler


class ReconciliationScheduleTest(unittest.TestCase):
    def test_current_snapshot_can_coalesce_the_due_runs(self):
        due_times, events, completed = self.resume_schedule(coalesce=True, event_count=1)
        self.assertEqual([EVENT_JOB_EXECUTED], [event.code for event in events])
        self.assertEqual([due_times[-1]], [event.scheduled_run_time for event in events])
        self.assertEqual(1, len(completed))
        print("coalesce=True: four due times, latest time executed once")

    def test_per_interval_reports_can_execute_each_due_run(self):
        due_times, events, completed = self.resume_schedule(coalesce=False, event_count=4)
        self.assertEqual([EVENT_JOB_EXECUTED] * 4, [event.code for event in events])
        self.assertEqual(due_times, [event.scheduled_run_time for event in events])
        self.assertEqual(4, len(completed))
        print("coalesce=False: all four due times executed in order")

    def resume_schedule(self, coalesce, event_count):
        interval = timedelta(minutes=1)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        first_due = now - 3 * interval - timedelta(seconds=15)
        due_times = [first_due + offset * interval for offset in range(4)]
        events = []
        completed = []
        observed = threading.Event()

        def reconcile():
            completed.append("warehouse report generated")

        def collect(event):
            events.append(event)
            if event.code != EVENT_JOB_EXECUTED or len(events) >= event_count:
                observed.set()

        scheduler = BackgroundScheduler(timezone=timezone.utc)
        scheduler.add_listener(collect, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)
        scheduler.add_job(
            reconcile,
            trigger="interval",
            minutes=1,
            id="warehouse-reconciliation",
            next_run_time=first_due,
            coalesce=coalesce,
            misfire_grace_time=600,
        )
        scheduler.start(paused=True)
        try:
            self.assertEqual([], completed)
            scheduler.resume()
            self.assertTrue(observed.wait(5), f"only received {len(events)} scheduled executions")
        finally:
            scheduler.shutdown(wait=True)
        return due_times, events, completed
