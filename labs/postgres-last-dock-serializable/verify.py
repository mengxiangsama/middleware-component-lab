from contextlib import ExitStack
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

LIVE = "SELECT count(*) FROM dock WHERE accepting"
CLOSE = "UPDATE dock SET accepting=false WHERE code=%s"
ISOLATION = {"REPEATABLE READ", "SERIALIZABLE"}


def exercise(opts, observer, level):
    assert level in ISOLATION
    observer.execute("UPDATE dock SET accepting=true")
    with ExitStack() as stack:
        clients = {key: stack.enter_context(psycopg.connect(**opts)) for key in ("east", "west")}

        def begin(conn):
            conn.execute("SET TRANSACTION ISOLATION LEVEL " + level)

        for conn in clients.values():
            begin(conn)
            assert conn.execute(LIVE).fetchone() == (2,)

        rejected = []
        for name, conn in clients.items():
            try:
                assert conn.execute(CLOSE, (name,)).rowcount == 1
            except psycopg.errors.SerializationFailure as error:
                assert error.sqlstate == "40001"
                rejected.append(name)
                conn.rollback()
        for name, conn in clients.items():
            if name in rejected:
                continue
            try:
                conn.commit()
            except psycopg.errors.SerializationFailure as error:
                assert error.sqlstate == "40001"
                rejected.append(name)
                conn.rollback()

        if level == "REPEATABLE READ":
            assert rejected == [] and observer.execute(LIVE).fetchone() == (0,)
            print("Repeatable Read: both saw 2, distinct writes both committed, active=0")
        else:
            assert len(rejected) == 1 and observer.execute(LIVE).fetchone() == (1,)
            retry = clients[rejected[0]]
            begin(retry)
            assert retry.execute(LIVE).fetchone() == (1,)
            # Real application reruns all the authorization/selection reads; this one now denies.
            retry.rollback()
            assert observer.execute(LIVE).fetchone() == (1,)
            print("Serializable: one 40001; whole-transaction retry sees last dock and declines")


def verify(port, data, password):
    opts = dict(host="127.0.0.1", port=port, user="lab", dbname="postgres", password=password,
                connect_timeout=3, options="-c statement_timeout=2500")
    with psycopg.connect(**opts, autocommit=True) as observer:
        assert Path(observer.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = observer.execute("SHOW server_version").fetchone()[0]
        observer.execute("CREATE TABLE dock (code TEXT PRIMARY KEY, accepting BOOLEAN NOT NULL)")
        observer.execute("INSERT INTO dock VALUES ('east', true), ('west', true)")
        exercise(opts, observer, "REPEATABLE READ")
        exercise(opts, observer, "SERIALIZABLE")
        print(f"PostgreSQL {version}; psycopg {psycopg.__version__}")


if __name__ == "__main__":
    helper = (Path(__file__).resolve().parents[1] /
              "postgres-shipment-check-not-valid" / "verify.py")
    spec = spec_from_file_location("local_pg_bootstrap", helper)
    bootstrap = module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.verify = verify
    bootstrap.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
