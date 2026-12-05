import java.lang.management.ManagementFactory;
import java.util.Arrays;
import java.util.Set;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.locks.ReentrantLock;
import java.util.stream.Collectors;

class Verify {
    static void check(boolean ok,Object diagnostic) {if(!ok)throw new AssertionError(diagnostic);}
    static Runnable incompatible(ReentrantLock first,ReentrantLock second,CountDownLatch held) {
        return ()-> {
            first.lock();
            try {
                held.countDown();
                held.await();
                second.lockInterruptibly();
                try { /* no mutation in the deliberately incompatible path */ }
                finally {second.unlock();}
            } catch(InterruptedException ignored) {Thread.currentThread().interrupt();}
            finally {first.unlock();}
        };
    }
    static void finish(Thread t) throws InterruptedException {
        t.join(2500);
        check(!t.isAlive(),"fixture thread not stopped: "+t.getName());
    }
    public static void main(String[] args) throws Exception {
        var mx=ManagementFactory.getThreadMXBean();
        check(mx.isSynchronizerUsageSupported(),"ownable synchronizer tracking unavailable");
        var order=new ReentrantLock();
        var stock=new ReentrantLock();
        var held=new CountDownLatch(2);
        var a=Thread.ofPlatform().daemon(true).start(incompatible(order,stock,held));
        var b=Thread.ofPlatform().daemon(true).start(incompatible(stock,order,held));
        try {
            check(held.await(2,TimeUnit.SECONDS),"first locks not reached");
            long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(3);
            long[] cycle=null;
            while(cycle==null && System.nanoTime()<until) {
                cycle=mx.findDeadlockedThreads();
                if(cycle==null)Thread.sleep(20);
            }
            check(cycle!=null,"no cycle detected");
            check(Arrays.stream(cycle).boxed().collect(Collectors.toSet())
                .equals(Set.of(a.threadId(),b.threadId())),Arrays.toString(cycle));
            check(mx.findMonitorDeadlockedThreads()==null,"monitor-only detector should not find this cycle");
            check(mx.getThreadInfo(a.threadId()).getLockOwnerId()==b.threadId(),"owner of A wait");
            check(mx.getThreadInfo(b.threadId()).getLockOwnerId()==a.threadId(),"owner of B wait");
        } finally {
            a.interrupt(); b.interrupt();
            finish(a); finish(b);
        }
        var updates=new AtomicInteger();
        Runnable ordered=()->{
            order.lock();
            try {
                stock.lock();
                try {updates.incrementAndGet();}
                finally {stock.unlock();}
            } finally {order.unlock();}
        };
        var c=Thread.ofPlatform().daemon(true).start(ordered);
        var e=Thread.ofPlatform().daemon(true).start(ordered);
        finish(c); finish(e);
        check(updates.get()==2,"both ordered writers should complete");
        check(mx.findDeadlockedThreads()==null,"cycle left behind");
        System.out.println("ReentrantLock cycle: monitor-only=none, full detector found both waited-on owners");
        System.out.println("fixture threads terminated; same lock ordering let both updates complete");
    }
}
