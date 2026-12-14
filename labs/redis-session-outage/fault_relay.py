"""Test-only RESP2 relay: close after a real reply or withhold it until client EOF."""
from collections import Counter
import socket
import threading


def frame(stream, depth=0, budget=None):
    """Read one complete RESP2 frame, preserving its original bytes."""
    if depth > 16:
        raise ValueError("RESP nesting limit")
    if budget is None:
        budget = [4 * 1024 * 1024]
    line = stream.readline(8193)
    if not line:
        raise EOFError()
    if len(line) > 8192 or not line.endswith(b"\r\n"):
        raise ValueError("RESP line limit or missing terminator")
    budget[0] -= len(line)
    if budget[0] < 0:
        raise ValueError("RESP message limit")
    kind, payload = line[:1], line[1:-2]
    if kind in (b"+", b"-"):
        return line, payload
    if kind == b":":
        return line, int(payload)
    if kind == b"$":
        size = int(payload)
        if size == -1:
            return line, None
        if not 0 <= size <= 1024 * 1024 or size + 2 > budget[0]:
            raise ValueError("RESP bulk limit")
        data = stream.read(size + 2)
        if len(data) != size + 2 or not data.endswith(b"\r\n"):
            raise EOFError()
        budget[0] -= len(data)
        return line + data, data[:-2]
    if kind == b"*":
        size = int(payload)
        if size == -1:
            return line, None
        if not 0 <= size <= 1024:
            raise ValueError("RESP array limit")
        parts, values = [line], []
        for _ in range(size):
            raw, value = frame(stream, depth + 1, budget)
            parts.append(raw)
            values.append(value)
        return b"".join(parts), values
    raise ValueError("unsupported RESP2 marker")


class ReplyDroppingRelay:
    def __init__(self, upstream_port):
        self.upstream_port = upstream_port
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.counts = Counter()
        self.replies = {}
        self.connections = set()
        self.workers = []
        self.armed = None
        self.dropped_reply = None
        self.reply_received = threading.Event()
        self.errors = []
        self.acceptor = threading.Thread(target=self.accept, name="session-test-relay")

    def __enter__(self):
        self.acceptor.start()
        return self

    def arm(self, command, *, hold_open=False):
        # Each fault has its own signal. An earlier connection cannot satisfy a later check.
        client_closed = threading.Event() if hold_open else None
        with self.lock:
            if self.armed is not None:
                raise RuntimeError("a reply is already armed")
            self.armed = (command.upper(), client_closed)
            self.dropped_reply = None
            self.reply_received.clear()
        return client_closed

    def count(self, command):
        with self.lock:
            return self.counts[command.upper()]

    def last_reply(self, command):
        with self.lock:
            return self.replies.get(command.upper())

    def accept(self):
        while not self.stopping.is_set():
            try:
                client, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self.lock:
                self.connections.add(client)
                worker = threading.Thread(target=self.forward, args=(client,), name="session-test-relay-client")
                self.workers.append(worker)
            worker.start()

    def forward(self, client):
        upstream = None
        try:
            client.settimeout(3)
            upstream = socket.create_connection(("127.0.0.1", self.upstream_port), timeout=3)
            with self.lock:
                self.connections.add(upstream)
            with client.makefile("rb") as incoming, upstream.makefile("rb") as outgoing:
                while not self.stopping.is_set():
                    raw, values = frame(incoming)
                    if not isinstance(values, list) or not values or not isinstance(values[0], bytes):
                        raise ValueError("expected a RESP command array")
                    command = values[0].decode("ascii").upper()
                    upstream.sendall(raw)
                    with self.lock:
                        self.counts[command] += 1
                    reply, _ = frame(outgoing)
                    with self.lock:
                        self.replies[command] = reply
                        drop = self.armed is not None and self.armed[0] == command
                        if drop:
                            _, client_closed = self.armed
                            self.armed = None
                            self.dropped_reply = reply
                            self.reply_received.set()
                    if drop:
                        if client_closed is None:
                            client.shutdown(socket.SHUT_RDWR)
                        else:
                            # No pipelining in this lab. Keep both sockets open while the
                            # caller's read times out. The 3s socket guard cannot signal EOF.
                            if incoming.read(1) != b"":
                                raise ValueError("unexpected data while withholding reply")
                            if not self.stopping.is_set():
                                client_closed.set()
                        break
                    client.sendall(reply)
        except (EOFError, ConnectionError, socket.timeout):
            pass
        except OSError as error:
            if not self.stopping.is_set():
                with self.lock:
                    self.errors.append(type(error).__name__)
        except (ValueError, UnicodeError) as error:
            with self.lock:
                self.errors.append(type(error).__name__)
        finally:
            for connection in (client, upstream):
                if connection is not None:
                    connection.close()
                    with self.lock:
                        self.connections.discard(connection)

    def __exit__(self, *_):
        self.stopping.set()
        self.listener.close()
        self.acceptor.join(timeout=3)
        with self.lock:
            connections = list(self.connections)
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        for worker in self.workers:
            worker.join(timeout=3)
        if self.acceptor.is_alive() or any(worker.is_alive() for worker in self.workers):
            raise RuntimeError("test relay thread did not stop")
