"""Run publisher and cold subscriber as separate JVMs on one isolated MySQL."""
import os
from pathlib import Path
import signal
import subprocess
import sys
from urllib import request, parse
import json

from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, data, jar):
    root = data.parent
    trust = root / "fixture-ca.p12"
    password = "local-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "fixture-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust), "-storetype",
                    "PKCS12", "-storepass", password], check=True, timeout=12)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    classes = root / "classes"
    classes.mkdir()
    sources = (HERE / "ReleaseCheck.java", HERE.parent / "jdk-localized-template-reload" / "Verify.java",
               HERE.parent / "mysql-checkout-reservation" / "StockCheckout.java")
    nacos = os.environ.get("LAB_PROMOTION_MODE") == "--nacos"
    libs = [jar]
    if nacos:
        libs += sorted(Path(os.environ["NACOS_LAB_JAVA_LIB"]).glob("jackson-*.jar"))
        sources += (HERE / "NacosAuthority.java",)
    deps = os.pathsep.join(str(p) for p in libs)
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-cp", deps,
                    "-d", str(classes), *(str(p) for p in sources)], check=True, timeout=20)
    for mode in ("publish", "cold"):
        subprocess.run(["java", "-cp", os.pathsep.join((str(classes), str(jar))), "ReleaseCheck",
                        mode, str(root / "rollback.properties")], env=env, check=True, timeout=18)
    if nacos:
        verify_nacos(os.environ["NACOS_LAB_BASE"], env, os.pathsep.join((str(classes), deps)))


def verify_nacos(base, env, classpath):
    opener = request.build_opener(request.ProxyHandler({}))
    fmt = "{0} sampai {1}; minimum {2,number,#,##0.00}; sisa {3,number,#,##0.00}"

    def publish(revision, prefix):
        data = parse.urlencode(dict(namespaceId="public", groupName="PROMOTION_ID",
            dataId="promotion-id.properties", content=f"revision={revision}\nbanner={prefix} {fmt}\ndetail={prefix} {fmt}\n")).encode()
        with opener.open(base + "/nacos/v3/admin/cs/config", data=data, timeout=6) as res:
            payload = json.load(res)
            assert payload["code"] == 0 and payload["data"] is True, payload

    def java(*args):
        return subprocess.run(["java", "-cp", classpath, "NacosAuthority", *args],
                              env=env, timeout=20, check=True, text=True, capture_output=True).stdout.strip()

    def render(source, version, key="promotion-id.properties", scope="promotion:id-ID"):
        expected = (f"{source} v{version} v{version} 10:00 sampai 20:00; minimum 1.234,50; sisa 12,34"
                    if source != "WITHHELD" else "WITHHELD")
        actual = java("render", base, key, scope)
        assert actual == expected, (expected, actual)
        print(actual)

    publish(3, "v3")
    render("MYSQL", 4)
    publish(4, "same-id-but-wrong")
    render("MYSQL", 4)
    publish(4, "v4")
    render("NACOS_MATCH", 4)
    publish(5, "v5")
    render("MYSQL", 4)
    render("WITHHELD", 0, scope="unapproved:id-ID")
    assert java("approve", "5") == "APPLIED"
    render("NACOS_MATCH", 5)
    render("MYSQL", 5, key="missing.properties")
    publish(4, "v4")
    render("MYSQL", 5)
    assert java("db-down", base, "promotion-id.properties", "promotion:id-ID") == "WITHHELD"
    print("new JVMs and actual Nacos requests: no unapproved advance or fallback to an old release")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, jar = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, jar))
