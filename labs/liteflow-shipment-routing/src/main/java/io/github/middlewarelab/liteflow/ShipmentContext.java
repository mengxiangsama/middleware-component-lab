package io.github.middlewarelab.liteflow;

public final class ShipmentContext {
    public enum Status {
        READY_TO_SHIP, READY_FOR_PICKUP, REJECTED
    }

    public record Result(Status status, String detail) {
    }

    private String rejectionReason;
    private Result result;

    void rejectBecause(String reason) {
        rejectionReason = reason;
    }

    String rejectionReason() {
        return rejectionReason;
    }

    void finish(Status status, String detail) {
        result = new Result(status, detail);
    }

    public Result result() {
        return result;
    }
}
