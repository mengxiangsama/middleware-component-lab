"""Disposable Spring Session and Tomcat instances with a real Redis outage."""
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import time

def require(condition, message):
    if not condition:
        raise AssertionError(message)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=4)


def start_redis(stack, server, cli, directory, port, password):
    directory.mkdir(exist_ok=True)
    with (directory / "redis.out").open("a") as log:
        process = subprocess.Popen([str(server), "--bind", "127.0.0.1", "--port", str(port),
                                    "--dir", str(directory), "--dbfilename", "dump.rdb",
                                    "--appendonly", "no", "--save", "", "--requirepass", password],
                                   stdout=log, stderr=subprocess.STDOUT)
    stack.callback(stop, process)

    def call(*args):
        return subprocess.check_output([str(cli), "-e", "--raw", "-h", "127.0.0.1", "-p", str(port), *args],
                                       env={**os.environ, "REDISCLI_AUTH": password}, text=True,
                                       stderr=subprocess.DEVNULL, timeout=2).strip()

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if call("PING") == "PONG":
                require("redis_version:7.4.12" in call("INFO", "server").splitlines(), "wrong Redis version")
                return process, call
        except subprocess.SubprocessError:
            time.sleep(.1)
    raise RuntimeError((directory / "redis.out").read_text()[-5000:])


def request(port, method, path, *, session=None, seed=None):
    headers = {}
    if session is not None:
        headers["Cookie"] = f"SESSION={session}"
    if seed is not None:
        headers["X-Lab-Seed"] = seed
    with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
        conn.request(method, path, headers=headers)
        response = conn.getresponse()
        cookies = SimpleCookie()
        for name,value in response.getheaders():
            if name.lower()=="set-cookie":
                cookies.load(value)
        return response.status, response.read(), cookies, response.getheader("Location")


def launch(stack, mode, java_src, cp, root, port, redis_pass, seed):
    work = root / mode
    work.mkdir()
    output = work / "server.out"
    with output.open("w") as log:
        proc = subprocess.Popen(["java","-cp",cp,str(java_src),str(port),str(work),mode],
                                env=dict(os.environ, LAB_REDIS_PASSWORD=redis_pass, LAB_FIXTURE_SEED=seed),
                                stdout=log, stderr=subprocess.STDOUT)
    stack.callback(stop,proc)
    deadline=time.monotonic()+20
    while time.monotonic()<deadline and proc.poll() is None:
        match=re.search(r"^LAB_HTTP_PORT=(\d+)",output.read_text(),re.M)
        if match and int(match[1])>0:
            return int(match[1])
        time.sleep(.1)
    raise RuntimeError(output.read_text()[-8000:])


def run(redis, cli, work, jars):
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1",0))
        port=probe.getsockname()[1]
    redis_pass,seed=secrets.token_urlsafe(24),secrets.token_urlsafe(24)
    store=work/"redis-data"
    src=Path(__file__).resolve().with_name("SessionServer.java")
    cp=str(jars/"*")
    with ExitStack() as stack:
        process, command=start_redis(stack,redis,cli,store,port,redis_pass)
        guarded=launch(stack,"guarded",src,cp,work,port,redis_pass,seed)
        baseline=launch(stack,"baseline",src,cp,work,port,redis_pass,seed)
        require(request(guarded,"GET","/draft")[0]==401,"no cookie should not authenticate")
        code,_,cookies,_=request(guarded,"POST","/fixture-session",seed=seed)
        require(code==204 and "SESSION" in cookies,"could not seed session")
        session=cookies["SESSION"].value
        require(request(guarded,"GET","/draft",session=session)[:2]==(200,b"2"),"guarded draft failed")
        require(request(baseline,"GET","/draft",session=session)[:2]==(200,b"2"),"baseline draft failed")
        require(command("SAVE")=="OK" and (store/"dump.rdb").exists(),"fixture snapshot failed")
        stop(process)
        code,_,_,_=request(baseline,"GET","/draft",session=session)
        require(code==500,f"unexpected baseline HTTP {code}")
        print("without outer boundary: Redis stopped -> HTTP 500")
        for method,path in (("GET","/draft"),("POST","/draft"),("POST","/logout")):
            code,body,cookies,location=request(guarded,method,path,session=session)
            require(code==503,f"{method} {path}: HTTP {code} {body!r}")
            require(not cookies and location is None,"failed request rewrote login state")
            require(json.loads(body)=={"code":"SESSION_STORE_UNAVAILABLE"},"wrong error body")
        require(request(guarded,"GET","/ready")[0]==204,"app not running during Redis fault")
        print("Redis stopped: draft read/write and logout 503, no Set-Cookie or redirect")
        _, _=start_redis(stack,redis,cli,store,port,redis_pass)
        deadline=time.monotonic()+12
        while True:
            code,body,_,_=request(guarded,"GET","/draft",session=session)
            if code==200:
                break
            require(code==503 and time.monotonic()<deadline,f"recovery HTTP {code} {body!r}")
            time.sleep(.15)
        require(body==b"2","same restored session did not retain the original draft")
        code,_,cookies,_=request(guarded,"POST","/logout",session=session)
        require(code==204 and "SESSION" in cookies and cookies["SESSION"]["max-age"]=="0","confirmed logout failed")
        require(request(guarded,"GET","/draft",session=session)[0]==401,"logged-out session still accepted")
        print("RDB restored with same cookie -> 200 draft=2; confirmed logout -> old cookie 401")


def interrupted(_signal,_frame):
    raise SystemExit(143)


if __name__=="__main__":
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
        signal.signal(sig,interrupted)
    run(*(Path(arg).resolve() for arg in sys.argv[1:]))
