#!/usr/bin/env python3
import argparse
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

from websockets.sync.client import connect


HOST = "127.0.0.1"
HERE = Path(__file__).resolve().parent
DEFAULT_JAR = HERE / "../netty-websocket/target/netty-websocket-lab-1.0.0-SNAPSHOT.jar"


@contextmanager
def running(command, log_path):
    with log_path.open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            yield process
        except Exception:
            print(f"{log_path.name}:\n{log_path.read_text(errors='replace')[-4000:]}")
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def backend_port(process, log_path):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and process.poll() is None:
        listener = re.search(r"Listening on ws://127\.0\.0\.1:(\d+)/ws", log_path.read_text(errors="replace"))
        if listener:
            return int(listener.group(1))
        time.sleep(0.05)
    raise RuntimeError(f"Netty did not report a listening port (exit={process.poll()})")


def free_port():
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        return listener.getsockname()[1]


def write_config(path, port, a_port, b_port, revision, a_state=""):
    config = HERE.joinpath("nginx.conf.in").read_text(encoding="utf-8")
    replacements = {"PROXY_PORT": port, "A_PORT": a_port, "B_PORT": b_port,
                    "REVISION": revision, "A_STATE": a_state}
    for key, value in replacements.items():
        config = config.replace(f"@{key}@", str(value))
    pending = path.with_suffix(".next")
    pending.write_text(config, encoding="utf-8")
    pending.replace(path)


def wait_for_revision(proxy, port, revision):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and proxy.poll() is None:
        try:
            with closing(HTTPConnection(HOST, port, timeout=0.3)) as client:
                client.request("GET", "/__lab_ready")
                with client.getresponse() as response:
                    if response.status == 200 and response.getheader("X-Lab-Revision") == revision:
                        return
        except (OSError, HTTPException):
            pass
        time.sleep(0.05)
    raise RuntimeError(f"NGINX did not begin serving revision {revision} (exit={proxy.poll()})")


def open_connection(port):
    return connect(f"ws://{HOST}:{port}/ws", proxy=None, compression=None,
                   open_timeout=5, close_timeout=2)


def handshake(websocket, revision):
    response = websocket.response
    if response.status_code != 101 or response.headers.get("X-Lab-Revision") != revision:
        raise RuntimeError(f"Expected a 101 handshake from {revision}, got {response}")
    return response.headers.get("X-Lab-Backend")


def echo(websocket, text):
    websocket.send(text)
    answer = websocket.recv(timeout=5)
    if answer != text:
        raise RuntimeError(f"Expected echo {text!r}, got {answer!r}")


def verify(port, reload_proxy):
    with open_connection(port) as first, open_connection(port) as second:
        tags = (handshake(first, "initial"), handshake(second, "initial"))
        if set(tags) != {"A", "B"}:
            raise RuntimeError(f"Expected two different upstreams, got {tags}")
        echo(first, "订单 42：打包完成")
        echo(second, "订单 43：等待揽件")
        print(f"Initial revision: two HTTP 101 upgrades reached {tags} and echoed messages")

        reload_proxy()
        for number in range(3):
            with open_connection(port) as new:
                backend = handshake(new, "drained")
                if backend != "B":
                    raise RuntimeError(f"Expected the new connection to reach B, got {backend}")
                echo(new, f"新连接 {number + 1}：查询订单进度")
        print("After reload: all three new HTTP 101 upgrades reached B and echoed messages")

        old_a = first if tags[0] == "A" else second
        echo(old_a, "订单 42：已发货")
        print("The original upgraded connection to A still echoed after A became down for new requests")


def run(nginx, java, jar):
    subprocess.run([nginx, "-v"], check=True, timeout=10)
    with TemporaryDirectory(prefix="nginx-netty-websocket-") as directory, ExitStack() as processes:
        scratch = Path(directory)
        ports = []
        for name in ("a", "b"):
            log = scratch / f"netty-{name}.log"
            backend = processes.enter_context(running([java, "-jar", str(jar), "0"], log))
            ports.append(backend_port(backend, log))

        port = free_port()
        config = scratch / "nginx.conf"
        scratch.joinpath("__lab_ready").write_text("ready\n", encoding="utf-8")
        write_config(config, port, *ports, "initial")
        command = [nginx, "-p", directory + "/", "-c", str(config), "-e", "stderr"]
        proxy = processes.enter_context(running(command + ["-g", "daemon off;"], scratch / "nginx.log"))
        wait_for_revision(proxy, port, "initial")

        def reload_proxy():
            write_config(config, port, *ports, "drained", a_state=" down")
            subprocess.run(command + ["-t", "-q"], check=True, timeout=10)
            subprocess.run(command + ["-s", "reload"], check=True, timeout=10)
            wait_for_revision(proxy, port, "drained")

        verify(port, reload_proxy)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx", help="path to the NGINX executable")
    parser.add_argument("--java", default="java", help="path to a JDK 17+ java executable")
    parser.add_argument("--jar", default=DEFAULT_JAR, type=Path, help="Netty lab shaded JAR")
    args = parser.parse_args()
    nginx, java = shutil.which(args.nginx), shutil.which(args.java)
    if nginx is None or java is None:
        parser.error("NGINX and Java are required; use PATH or pass --nginx and --java")
    if not args.jar.is_file():
        parser.error(f"Netty JAR is missing: {args.jar}; build the existing Netty lab first")
    run(str(Path(nginx).resolve()), str(Path(java).resolve()), args.jar.resolve())


if __name__ == "__main__":
    main()
