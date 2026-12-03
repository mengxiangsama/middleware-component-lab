package io.github.middlewarelab.temporal;

import io.temporal.workflow.QueryMethod;
import io.temporal.workflow.SignalMethod;
import io.temporal.workflow.WorkflowInterface;
import io.temporal.workflow.WorkflowMethod;

@WorkflowInterface
public interface ShipmentApprovalWorkflow {
    @WorkflowMethod
    ApprovalResult awaitApproval();

    @SignalMethod
    void approve(ApprovalSignal signal);

    @QueryMethod
    ApprovalStatus status();

    enum Phase {
        WAITING, APPROVED
    }

    record ApprovalSignal(String shipmentId, String approver) {
    }

    record ApprovalStatus(Phase phase, int ignoredSignals) {
    }

    record ApprovalResult(String shipmentId, String approver) {
    }
}
