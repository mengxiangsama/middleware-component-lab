package io.github.middlewarelab.temporal;

import io.github.middlewarelab.temporal.ShipmentApprovalWorkflow.ApprovalResult;
import io.github.middlewarelab.temporal.ShipmentApprovalWorkflow.ApprovalSignal;
import io.github.middlewarelab.temporal.ShipmentApprovalWorkflow.ApprovalStatus;
import io.temporal.client.WorkflowClient;
import io.temporal.client.WorkflowOptions;
import io.temporal.client.WorkflowStub;
import io.temporal.testing.TestWorkflowEnvironment;
import io.temporal.worker.Worker;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.time.Duration;
import java.util.concurrent.TimeUnit;

import static io.github.middlewarelab.temporal.ShipmentApprovalWorkflow.Phase.APPROVED;
import static io.github.middlewarelab.temporal.ShipmentApprovalWorkflow.Phase.WAITING;
import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentApprovalWorkflowTest {
    private static final String TASK_QUEUE = "shipment-approval";

    @Test
    @Timeout(30)
    void waitsForApprovalOfTheSameShipment() throws Exception {
        try (TestWorkflowEnvironment env = TestWorkflowEnvironment.newInstance()) {
            Worker worker = env.newWorker(TASK_QUEUE);
            worker.registerWorkflowImplementationTypes(ShipmentApprovalWorkflowImpl.class);
            env.start();

            ShipmentApprovalWorkflow workflow = env.getWorkflowClient().newWorkflowStub(
                    ShipmentApprovalWorkflow.class,
                    WorkflowOptions.newBuilder().setTaskQueue(TASK_QUEUE).setWorkflowId("SHIP-101").build()
            );
            WorkflowClient.start(workflow::awaitApproval);

            ApprovalStatus initial = workflow.status();
            assertEquals(new ApprovalStatus(WAITING, 0), initial);
            System.out.println("Before any signal: " + initial);

            workflow.approve(new ApprovalSignal("SHIP-404", "warehouse-supervisor"));
            ApprovalStatus afterWrongShipment = waitForIgnoredSignal(workflow);
            assertEquals(new ApprovalStatus(WAITING, 1), afterWrongShipment);
            System.out.println("After SHIP-404 signal: " + afterWrongShipment);

            workflow.approve(new ApprovalSignal("SHIP-101", "warehouse-supervisor"));
            ApprovalResult result = WorkflowStub.fromTyped(workflow)
                    .getResult(10, TimeUnit.SECONDS, ApprovalResult.class);
            assertEquals(new ApprovalResult("SHIP-101", "warehouse-supervisor"), result);
            assertEquals(new ApprovalStatus(APPROVED, 1), workflow.status());
            System.out.println("After SHIP-101 signal: APPROVED " + result);
        }
    }

    private ApprovalStatus waitForIgnoredSignal(ShipmentApprovalWorkflow workflow)
            throws InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
        ApprovalStatus status = workflow.status();
        while (status.ignoredSignals() == 0 && System.nanoTime() < deadline) {
            Thread.sleep(25);
            status = workflow.status();
        }
        return status;
    }
}
