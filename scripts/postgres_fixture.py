"""Disposable loopback-only PostgreSQL and pgvector verification fixture."""
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time


@contextmanager
def postgres_fixture():
    import psycopg

    package = importlib.util.find_spec("pgserver")
    if package is None or package.origin is None:
        raise RuntimeError("Install the dev extra to run the bundled PostgreSQL test fixture.")
    binaries = Path(package.origin).parent/"pginstall"/"bin"
    with TemporaryDirectory(prefix="ops-pg-") as folder:
        root = Path(folder)
        data = root/"db"
        initialized = subprocess.run([str(binaries/"initdb"),"-D",str(data),
                                      "--username=opsdemo","--auth=trust","--encoding=UTF8",
                                      "--locale=C","--no-sync"],capture_output=True,text=True,timeout=24)
        if initialized.returncode:
            raise RuntimeError(initialized.stderr)
        with socket.socket() as port_holder:
            port_holder.bind(("127.0.0.1",0))
            port = port_holder.getsockname()[1]
        uri = f"postgresql://opsdemo@127.0.0.1:{port}/postgres"
        with (root/"server.log").open("w+") as log:
            server = subprocess.Popen([str(binaries/"postgres"),"-D",str(data),"-h","127.0.0.1","-p",str(port),
                                       "-k","","-c","shared_buffers=16MB","-c","dynamic_shared_memory_type=mmap",
                                       "-c","max_connections=32"],stdout=log,stderr=subprocess.STDOUT,text=True)
            try:
                for _ in range(80):
                    try:
                        with psycopg.connect(uri,connect_timeout=1) as connection:
                            connection.execute("SELECT 1")
                        break
                    except psycopg.OperationalError:
                        if server.poll() is not None:
                            log.seek(0)
                            raise RuntimeError(log.read()) from None
                        time.sleep(.08)
                else:
                    log.seek(0)
                    raise RuntimeError("PostgreSQL startup timed out. " + log.read())
                yield uri
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)
