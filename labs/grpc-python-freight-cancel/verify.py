"""Real loopback RPCs. Events hold the simulated rate lookup at a cancellation point."""
from contextlib import ExitStack, contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Event

import grpc

import freight_pb2 as pb
import freight_pb2_grpc as rpc


@dataclass
class Lookup:
    cents: int | None = 1749
    started: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    stopped: Event = field(default_factory=Event)
    computed: Event = field(default_factory=Event)


class Rates(rpc.RatesServicer):
    def __init__(self, states):
        self.states = states

    def Lookup(self, request, context):
        if request.shipment_ref not in self.states:
            context.abort(grpc.StatusCode.NOT_FOUND, "unknown shipment")
        s = self.states[request.shipment_ref]
        s.started.set()
        try:
            # A real DB/HTTP lookup needs its own cancellation or timeout API.
            while not s.release.wait(0.02):
                if not context.is_active():
                    context.abort(grpc.StatusCode.CANCELLED, "stop rate computation")
            if not context.is_active():
                context.abort(grpc.StatusCode.CANCELLED, "stop rate computation")
            s.computed.set()
            return pb.QuoteReply() if s.cents is None else pb.QuoteReply(cents=s.cents)
        finally:
            s.stopped.set()


class Preview(rpc.PreviewServicer):
    def __init__(self, backend, broken=False):
        self.backend = backend
        self.broken = broken

    def Quote(self, request, context):
        remaining = context.time_remaining()
        budget = 5 if self.broken or remaining is None else min(5, remaining)
        if budget <= 0:
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "no downstream budget")
        call = self.backend.Lookup.future(request, timeout=budget)
        if not self.broken and not context.add_callback(call.cancel):
            call.cancel()  # Inbound call already terminated before installing the callback.
        try:
            reply = call.result()
        except grpc.FutureCancelledError:
            context.abort(grpc.StatusCode.CANCELLED, "preview cancelled")
        except grpc.RpcError as error:
            context.abort(error.code(), "rate lookup did not complete")
        if not reply.HasField("cents") or reply.cents < 0:
            context.abort(grpc.StatusCode.DATA_LOSS, "missing or negative freight")
        return reply


@contextmanager
def serving(register, instance):
    with ThreadPoolExecutor(max_workers=3) as pool:
        server = grpc.server(pool)
        register(instance, server)
        port = server.add_insecure_port("127.0.0.1:0")
        if not port:
            raise RuntimeError("loopback bind failed")
        server.start()
        try:
            with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
                grpc.channel_ready_future(channel).result(timeout=5)
                yield channel
        finally:
            server.stop(0).wait(timeout=5)


def deadline(call):
    try:
        call.result(timeout=3)
    except grpc.RpcError as error:
        assert error.code() == grpc.StatusCode.DEADLINE_EXCEEDED, error
    else:
        raise AssertionError("expected deadline")


def run():
    states = {key: Lookup() for key in ("wrong", "deadline", "cancel", "ok")}
    states["ok"].release.set()
    for ref, cents in (("retry", None), ("negative", -1), ("free", 0)):
        states[ref] = Lookup(cents=cents)
        states[ref].release.set()
    with ExitStack() as stack:
        rate_channel = stack.enter_context(serving(rpc.add_RatesServicer_to_server, Rates(states)))
        rates = rpc.RatesStub(rate_channel)
        clients = [
            rpc.PreviewStub(stack.enter_context(serving(rpc.add_PreviewServicer_to_server, Preview(rates, bad))))
            for bad in (True, False)
        ]

        def call(stub, name, timeout):
            return stub.Quote.future(pb.QuoteRequest(shipment_ref=name), timeout=timeout)

        for ref in ("retry", "negative"):
            try:
                invalid = call(clients[1], ref, 3).result(timeout=4)
            except grpc.RpcError as exc:
                assert exc.code() == grpc.StatusCode.DATA_LOSS, exc
            else:
                raise AssertionError(f"{ref} accepted as {invalid.cents} cents")
        free = call(clients[1], "free", 3).result(timeout=4)
        assert free.HasField("cents") and free.cents == 0
        states["retry"].cents = 1749
        for _ in range(2):
            recovered = call(clients[1], "retry", 3).result(timeout=4)
            assert recovered.HasField("cents") and recovered.cents == 1749
        print("missing=DATA_LOSS negative=DATA_LOSS free=0 retry=1749 replay=1749")

        wrong = states["wrong"]
        pending = call(clients[0], "wrong", 1)
        assert wrong.started.wait(0.8)
        deadline(pending)
        assert not wrong.stopped.is_set()
        wrong.release.set()
        assert wrong.stopped.wait(1) and wrong.computed.is_set()
        print("control: caller timed out, downstream still computed an unused 1749-cent quote")

        fixed = states["deadline"]
        pending = call(clients[1], "deadline", 1)
        assert fixed.started.wait(0.8)
        deadline(pending)
        assert fixed.stopped.wait(1) and not fixed.computed.is_set()

        cancelled = states["cancel"]
        pending = call(clients[1], "cancel", 15)
        assert cancelled.started.wait(2) and pending.cancel()
        assert cancelled.stopped.wait(1) and not cancelled.computed.is_set()
        try:
            pending.result()
        except grpc.FutureCancelledError:
            pass
        else:
            raise AssertionError("explicit cancellation did not reach client future")
        assert call(clients[1], "ok", 3).result(timeout=4).cents == 1749
        print("fixed: deadline and explicit cancellation both stop lookup; normal quote is 1749 cents")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    run()
