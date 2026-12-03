"""Verify native CoreDNS conditional forwarding on three local DNS listeners."""

import argparse
from contextlib import ExitStack
from errno import EADDRINUSE
import os
from pathlib import Path
import re
from shutil import which
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


LAB = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
SHIPPING = "shipping.corp.example."
RETURNS = "returns.corp.example."
LOCAL = "lab.corp.example."


def allocate_ports():
    ports = []
    with ExitStack() as reservations:
        while len(ports) < 3:
            tcp = reservations.enter_context(socket.socket())
            tcp.bind((LOOPBACK, 0))
            port = tcp.getsockname()[1]
            udp = reservations.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            try:
                udp.bind((LOOPBACK, port))
            except OSError as error:
                if error.errno != EADDRINUSE:
                    raise
                continue
            ports.append(port)
    return ports


def stop(server):
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=4)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()


def start(cleanup, binary, port, config, log, variables):
    with log.open("w", encoding="utf-8") as stream:
        server = subprocess.Popen([binary, "-conf", config, "-dns.port", str(port)],
                                  cwd=LAB, env={**os.environ, **variables},
                                  stdout=stream, stderr=subprocess.STDOUT)
    cleanup.callback(stop, server)
    return server


def query(port, name, *, tcp=False):
    command = ["dig", f"@{LOOPBACK}", "-p", str(port), name, "A", "+norecurse", "+time=1", "+tries=1",
               "+noall", "+comments", "+answer", "+authority"]
    if tcp:
        command.append("+tcp")
    return subprocess.run(command, text=True, capture_output=True, timeout=3)


def wait_ready(server, log, port, name):
    deadline = monotonic() + 10
    while monotonic() < deadline and server.poll() is None:
        result = query(port, name)
        if result.returncode == 0 and "status: NOERROR," in result.stdout:
            return
        sleep(0.1)
    raise RuntimeError(f"CoreDNS on port {port} did not become ready.\n{log.read_text()}")


def expect(actual, expected, detail, response):
    if actual != expected:
        raise AssertionError(f"{detail}: expected {expected!r}, got {actual!r}\n{response}")


def checked_reply(port, name, status, *, authoritative=True, tcp=False):
    result = query(port, name, tcp=tcp)
    expect(result.returncode, 0, f"dig {name}", result.stdout + result.stderr)
    response = result.stdout
    statuses = re.findall(r"status: (\w+),", response)
    flags = re.findall(r"flags: ([^;]*);", response)
    expect(statuses, [status], f"Response code for {name}", response)
    expect(len(flags), 1, f"Response flags for {name}", response)
    expect("aa" in flags[0].split(), authoritative, f"Authoritative flag for {name}", response)
    return response


def records(response, record_type):
    return [fields for line in response.splitlines()
            if len(fields := line.split()) >= 5 and fields[2:4] == ["IN", record_type]]


def check_address(port, name, address, *, tcp=False):
    response = checked_reply(port, name, "NOERROR", tcp=tcp)
    expect([(row[0], row[4]) for row in records(response, "A")], [(name, address)],
           f"A record for {name}", response)


def check_missing(port, zone):
    name = "missing." + zone
    response = checked_reply(port, name, "NXDOMAIN")
    expect(records(response, "A"), [], f"Answer for missing name {name}", response)
    expect([(row[0], row[4]) for row in records(response, "SOA")], [(zone, "ns." + zone)],
           f"Authority for missing name {name}", response)
    print(f"{name} -> NXDOMAIN, aa, SOA {zone}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="coredns", help="CoreDNS executable")
    parser.add_argument("--serve", action="store_true", help="Leave the local lab open until Ctrl-C")
    args = parser.parse_args()
    binary = which(args.binary)
    if not binary or not which("dig"):
        parser.error("CoreDNS and dig must be installed")
    binary = str(Path(binary).resolve())
    print(subprocess.check_output([binary, "-version"], text=True, timeout=5).strip())
    shipping_port, returns_port, front_port = allocate_ports()
    with TemporaryDirectory(prefix="coredns-conditional-") as path, ExitStack() as cleanup:
        logs = Path(path)
        for zone, filename, port, address in (
                (SHIPPING, "shipping.zone", shipping_port, "192.0.2.10"),
                (RETURNS, "returns.zone", returns_port, "198.51.100.10")):
            log = logs / filename
            server = start(cleanup, binary, port, "Corefile.authority", log,
                           {"LAB_ZONE": zone, "LAB_ZONE_FILE": filename})
            wait_ready(server, log, port, "api." + zone)
            check_address(port, "api." + zone, address)

        log = logs / "front.log"
        server = start(cleanup, binary, front_port, "Corefile.front", log,
                       {"LAB_SHIPPING_PORT": str(shipping_port), "LAB_RETURNS_PORT": str(returns_port)})
        wait_ready(server, log, front_port, "status." + LOCAL)
        print(f"Front port={front_port}, shipping upstream={shipping_port}, returns upstream={returns_port}")
        for name, address in (("api." + SHIPPING, "192.0.2.10"),
                              ("api." + RETURNS, "198.51.100.10"), ("status." + LOCAL, "203.0.113.10")):
            check_address(front_port, name, address)
            print(f"{name} -> {address}, aa")
        check_address(front_port, "api." + SHIPPING, "192.0.2.10", tcp=True)
        print("Shipping query over TCP returned the same authoritative address")
        for zone in (SHIPPING, RETURNS, LOCAL):
            check_missing(front_port, zone)
        checked_reply(front_port, "outside.corp.example.", "REFUSED", authoritative=False)
        print("outside.corp.example. -> REFUSED")

        if args.serve:
            print("Run dig against the displayed front port. Press Ctrl-C to stop.")
            try:
                while True:
                    sleep(1)
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
