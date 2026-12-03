package io.github.middlewarelab.temporal;

import io.temporal.workflow.Workflow;

public final class ShipmentApprovalWorkflowImpl implements ShipmentApprovalWorkflow {
    private String approver;
    private int ignoredSignals;

    @Override
    public ApprovalResult awaitApproval() {
        Workflow.await(() -> approver != null);
        return new ApprovalResult(Workflow.getInfo().getWorkflowId(), approver);
    }

    @Override
    public void approve(ApprovalSignal signal) {
        if (!Workflow.getInfo().getWorkflowId().equals(signal.shipmentId())) {
            ignoredSignals++;
            return;
        }
        if (approver == null) {
            approver = signal.approver();
        }
    }

    @Override
    public ApprovalStatus status() {
        Phase phase = approver == null ? Phase.WAITING : Phase.APPROVED;
        return new ApprovalStatus(phase, ignoredSignals);
    }
}
