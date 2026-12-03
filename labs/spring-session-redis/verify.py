"""Build two loopback servlet processes and verify one Redis-backed login."""

import base64
from contextlib import ExitStack
from dataclasses import dataclass
from http.client import HTTPConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode


LAB = Path(__file__).resolve().parent
REPO = LAB.parent.parent
IMAGE = "redis:8.12.0-alpine@sha256:5af80107c1eeecb484a2269b80a26d12bfa6521787da4663bd9f19f60a163483"
NAMESPACE = "lab:orders"


def command(*args, timeout=30):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    location: str | None
    cookies: SimpleCookie


def request(port, method, path, *, session=None, csrf=None, form=None):
    headers = {}
    body = None
    if session is not None:
        headers["Cookie"] = f"SESSION={session}"
    if csrf is not None:
        headers[csrf["header"]] = csrf["token"]
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form)
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers)
        reply = conn.getresponse()
        cookies = SimpleCookie()
        for name, value in reply.getheaders():
            if name.lower() == "set-cookie":
                cookies.load(value)
        return Response(reply.status, reply.read(), reply.getheader("Location"), cookies)
    finally:
        conn.close()


def csrf_for(port, session=None):
    reply = request(port, "GET", "/csrf", session=session)
    require(reply.status == 200, f"CSRF endpoint returned HTTP {reply.status}")
    return json.loads(reply.body), reply.cookies


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start_app(stack, jar, directory, instance, redis_port, password):
    output = directory / f"app-{instance}.log"
    env = {**os.environ, "LAB_LOGIN_PASSWORD": password}
    java_home = env.get("JAVA_HOME")
    java = Path(java_home) / "bin" / "java" if java_home else "java"
    with output.open("w") as log:
        process = subprocess.Popen(
            [java, "-jar", str(jar), "--server.port=0", f"--lab.instance={instance}",
             f"--spring.data.redis.port={redis_port}"],
            env=env, stdout=log, stderr=subprocess.STDOUT,
        )
    stack.callback(stop, process)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and process.poll() is None:
        match = re.search(r"Tomcat started on port (\d+)", output.read_text())
        if match:
            port = int(match[1])
            readiness = request(port, "GET", "/ready")
            require(readiness.status == 200 and readiness.body.decode() == instance,
                    f"Unexpected readiness result from instance {instance}")
            print(f"Instance {instance}: PID {process.pid}, HTTP {port}")
            return port
        time.sleep(0.2)
    raise RuntimeError(f"Instance {instance} did not start:\n{output.read_text()[-5000:]}")


def redis_cli(container, *args):
    return command("docker", "exec", container, "redis-cli", "--raw", *args)


def start_redis(stack):
    container = f"mcl-session-{secrets.token_hex(8)}"
    stack.callback(subprocess.run, ["docker", "rm", "-fv", container],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    command("docker", "run", "-d", "--name", container, "-p", "127.0.0.1::6379",
            IMAGE, "redis-server", "--save", "", "--appendonly", "no", timeout=180)
    endpoint = command("docker", "port", container, "6379/tcp")
    require(endpoint.startswith("127.0.0.1:"), f"Unexpected Redis binding: {endpoint}")
    port = int(endpoint.split(":")[-1])
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            if redis_cli(container, "PING") == "PONG":
                version = re.search(r"redis_version:([^\r\n]+)", redis_cli(container, "INFO", "server"))
                require(version is not None, "Redis did not report its version")
                print(f"Redis version: {version[1]}")
                return container, port
        except subprocess.CalledProcessError:
            pass
        time.sleep(0.2)
    raise TimeoutError("Redis did not become ready")


def check_flow(a, b, redis, password):
    require(request(b, "GET", "/order-draft").status == 401, "B accepted an unauthenticated request")
    csrf, cookies = csrf_for(a)
    prelogin = cookies["SESSION"].value
    login = request(a, "POST", "/login", session=prelogin, csrf=csrf,
                    form={"username": "buyer", "password": password})
    require(login.status == 302 and (login.location or "").endswith("/order-draft"),
            f"A login failed: HTTP {login.status}, Location {login.location}")
    session = login.cookies["SESSION"].value
    require(session != prelogin, "Successful login did not rotate the session ID")
    session_id = base64.b64decode(session, validate=True).decode()
    key = f"{NAMESPACE}:sessions:{session_id}"
    require(redis_cli(redis, "TYPE", key) == "hash", "The login session was not saved as a Redis hash")
    ttl = int(redis_cli(redis, "TTL", key))
    require(0 < ttl <= 300, f"Unexpected session TTL: {ttl}")

    csrf, _ = csrf_for(a, session)
    update = request(b, "POST", "/order-draft", session=session, csrf=csrf, form={"quantity": "2"})
    require(update.status == 200 and json.loads(update.body) == {
        "instance": "B", "buyer": "buyer", "quantity": 2,
    }, f"B did not accept the login and update the draft: HTTP {update.status}")
    read = request(a, "GET", "/order-draft", session=session)
    require(read.status == 200 and json.loads(read.body) == {
        "instance": "A", "buyer": "buyer", "quantity": 2,
    }, f"A did not read the updated draft: HTTP {read.status}")
    require(redis_cli(redis, "HEXISTS", key, "sessionAttr:draftQuantity") == "1",
            "Redis does not have the saved draft attribute")
    print(f"A login -> B draft quantity=2 -> A reads quantity=2; Redis session hash TTL={ttl}s")

    logout = request(b, "POST", "/logout", session=session, csrf=csrf)
    require(logout.status == 302 and logout.cookies["SESSION"]["max-age"] == "0",
            "B logout did not expire the session cookie")
    require(redis_cli(redis, "EXISTS", key) == "0", "Logout did not delete the Redis session hash")
    for port in (a, b):
        require(request(port, "GET", "/order-draft", session=session).status == 401,
                f"HTTP {port} still accepted the original session after logout")
    print("B logout -> Redis hash removed -> old cookie gets HTTP 401 on both A and B")


def main():
    with TemporaryDirectory(prefix="mcl-session-build-") as temp, ExitStack() as stack:
        work = Path(temp)
        shutil.copy2(LAB / "pom.xml", work)
        shutil.copytree(LAB / "src", work / "src")
        subprocess.run([str(REPO / "mvnw"), "-B", "-ntp", "-f", str(work / "pom.xml"), "package"],
                       cwd=REPO, check=True, timeout=240)
        jar = work / "target" / "spring-session-redis-lab-1.0.0-SNAPSHOT.jar"
        redis, redis_port = start_redis(stack)
        password = secrets.token_urlsafe(24)
        a = start_app(stack, jar, work, "A", redis_port, password)
        b = start_app(stack, jar, work, "B", redis_port, password)
        check_flow(a, b, redis, password)


if __name__ == "__main__":
    main()
