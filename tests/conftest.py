import threading

import pytest

from as_of_incident.cases import bundled_case
from as_of_incident.server import make_server


@pytest.fixture(scope="session")
def served():
    """Start a server for any case and return its base URL."""
    running = []

    def start(case):
        server = make_server(case, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in running:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="session")
def demo_url(served):
    return served(bundled_case())
