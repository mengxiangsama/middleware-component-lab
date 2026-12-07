import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

class Verify {
    static void expect(boolean ok, String detail) {
        if (!ok) throw new AssertionError(detail);
    }

    public static void main(String[] args) throws Exception {
        var capacity = new Semaphore(2, true);
        capacity.acquire(2);
        int held = 2;
        var fullExportRan = new AtomicBoolean();
        var fullExport = new Thread(() -> {
            try {
                capacity.acquire(2);
                try {
                    fullExportRan.set(true);
                } finally {
                    capacity.release(2);
                }
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        }, "full-export");
        fullExport.start();
        try {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
            while (!capacity.hasQueuedThreads() && System.nanoTime() < deadline) Thread.sleep(1);
            expect(capacity.hasQueuedThreads(), "two-unit export must be queued");
            capacity.release();
            held--;
            expect(capacity.availablePermits() == 1, "exactly one permit released");
            expect(!capacity.tryAcquire(1, 0, TimeUnit.NANOSECONDS),
                   "timed fast path must respect fair queue");
            expect(capacity.availablePermits() == 1, "attempt failed; no permit to release");
            expect(capacity.tryAcquire(), "untimed fast path barges into fair queue");
            held++;
            expect(!fullExportRan.get(), "queued export cannot fit in one permit");
            System.out.println("fair=true queued_needs=2 released=1 timed_zero=false untimed=true");
            capacity.release(held);
            held = 0;
            fullExport.join(3000);
            expect(!fullExport.isAlive() && fullExportRan.get(), "full export did not run");
            expect(capacity.availablePermits() == 2, "capacity not returned");
            System.out.println("queued_export=COMPLETED final_capacity=2");
        } finally {
            if (held > 0) capacity.release(held);
            if (fullExport.isAlive()) {
                fullExport.interrupt();
                fullExport.join(1000);
            }
        }
    }
}
