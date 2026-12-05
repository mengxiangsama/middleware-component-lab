package io.github.middlewarelab.temporal;

import io.temporal.activity.ActivityInterface;
import io.temporal.activity.ActivityMethod;
import io.temporal.activity.ActivityOptions;
import io.temporal.client.WorkflowOptions;
import io.temporal.common.WorkflowExecutionHistory;
import io.temporal.testing.TestWorkflowEnvironment;
import io.temporal.testing.WorkflowReplayer;
import io.temporal.worker.NonDeterministicException;
import io.temporal.workflow.Workflow;
import io.temporal.workflow.WorkflowInterface;
import io.temporal.workflow.WorkflowMethod;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

public class ShipmentReplayTest {
    static final String QUEUE = "lab-shipments";
    static final String CHANGE = "add-dispatch-audit-v1";

    @WorkflowInterface
    public interface Shipment {
        @WorkflowMethod String run(String shipmentId);
    }

    @ActivityInterface
    public interface Audit {
        @ActivityMethod String record(String shipmentId);
    }

    public static class Original implements Shipment {
        public String run(String id) {
            Workflow.sleep(Duration.ofSeconds(2));
            return "ready:" + id;
        }
    }

    static String audit(String id) {
        var options=ActivityOptions.newBuilder().setStartToCloseTimeout(Duration.ofSeconds(5)).build();
        return Workflow.newActivityStub(Audit.class,options).record(id);
    }

    public static class Incompatible implements Shipment {
        public String run(String id) {
            String stamp=audit(id); // old history had a timer here, not an activity command
            Workflow.sleep(Duration.ofSeconds(2));
            return "ready:" + stamp;
        }
    }

    public static class Versioned implements Shipment {
        public String run(String id) {
            int version=Workflow.getVersion(CHANGE,Workflow.DEFAULT_VERSION,1);
            String stamp=version==Workflow.DEFAULT_VERSION?id:audit(id);
            Workflow.sleep(Duration.ofSeconds(2));
            return "ready:" + stamp;
        }
    }

    static WorkflowExecutionHistory complete(Class<? extends Shipment> implementation,String id,
                                             String result,int expectAudits) {
        try(var environment=TestWorkflowEnvironment.newInstance()) {
            var calls=new AtomicInteger();
            var worker=environment.newWorker(QUEUE);
            worker.registerWorkflowImplementationTypes(implementation);
            worker.registerActivitiesImplementations((Audit) shipment -> {
                calls.incrementAndGet();
                return shipment+"-audited";
            });
            environment.start();
            var options=WorkflowOptions.newBuilder().setTaskQueue(QUEUE).setWorkflowId(id)
                .setWorkflowRunTimeout(Duration.ofSeconds(30)).build();
            var client=environment.getWorkflowClient();
            assertEquals(result,client.newWorkflowStub(Shipment.class,options).run(id));
            assertEquals(expectAudits,calls.get());
            return client.fetchHistory(id);
        }
    }

    @Test
    void aVersionGuardKeepsTheOldCommandSequence() throws Exception {
        WorkflowExecutionHistory old=complete(Original.class,"old-001","ready:old-001",0);
        WorkflowReplayer.replayWorkflowExecution(old,Original.class);
        Throwable e=assertThrows(Exception.class,
            () -> WorkflowReplayer.replayWorkflowExecution(old,Incompatible.class));
        boolean nondeterministic=false;
        for(Throwable t=e;t!=null;t=t.getCause()) {
            if(t instanceof NonDeterministicException) { nondeterministic=true; break; }
        }
        // This SDK can surface the original exception in the replay query diagnostic text.
        String diagnostic=String.valueOf(e.getMessage());
        assertTrue(nondeterministic || diagnostic.contains("NonDeterministicException"));
        assertTrue(diagnostic.contains("EVENT_TYPE_TIMER_STARTED")
            && diagnostic.contains("COMMAND_TYPE_SCHEDULE_ACTIVITY_TASK"),
            "expected the original timer to conflict with the new activity: "+e);
        WorkflowReplayer.replayWorkflowExecution(old,Versioned.class);
        WorkflowExecutionHistory fresh=complete(Versioned.class,"fresh-001","ready:fresh-001-audited",1);
        WorkflowReplayer.replayWorkflowExecution(fresh,Versioned.class);
        System.out.println("old replay: original and versioned pass, unguarded new activity is nondeterministic");
        System.out.println("new execution: versioned branch invoked audit once; new history also replays");
    }
}
