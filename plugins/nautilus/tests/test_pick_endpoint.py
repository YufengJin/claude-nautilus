"""cross-eval/scripts/pick_endpoint.py: collide with nothing, touch nothing."""
from __future__ import annotations

import json
import socket

import pytest

from cli_helpers import FakeBin, run_cli

SCRIPT = "skills/cross-eval/scripts/pick_endpoint.py"


@pytest.fixture
def fake(tmp_path):
    fake = FakeBin(tmp_path)
    fake.add("docker", "exit 99")
    return fake


@pytest.fixture
def listener():
    sockets = []

    def _listen(host: str = "127.0.0.1") -> int:
        s = socket.socket()
        sockets.append(s)
        s.bind((host, 0))
        s.listen()
        return s.getsockname()[1]
    yield _listen
    for s in sockets:
        s.close()


def names(fake: FakeBin, *taken: str) -> None:
    fake.add("docker", "cat <<'NAMES'\n" + "\n".join(taken) + "\nNAMES")


@pytest.mark.parametrize("held_on, asked_for", [
    ("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "127.0.0.1"), ("127.0.0.1", "0.0.0.0"),
])
def test_a_requested_busy_port_fails_instead_of_moving(fake, listener, held_on, asked_for):
    port = listener(held_on)
    proc = run_cli(SCRIPT, "--host", asked_for, "--port", port, env=fake.env())
    assert proc.returncode == 4
    assert proc.stdout == ""
    assert str(port) in proc.stderr


def test_a_requested_free_port_is_returned_unchanged(fake):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = run_cli(SCRIPT, "--port", port, env=fake.env())
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert (out["host"], out["port"]) == ("127.0.0.1", port)


def test_an_unrequested_port_skips_a_busy_one_and_can_be_bound(fake, listener):
    busy = listener()
    proc = run_cli(SCRIPT, "--start-port", busy, env=fake.env())
    assert proc.returncode == 0
    port = json.loads(proc.stdout)["port"]
    assert port > busy
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))


@pytest.mark.parametrize("taken, expected", [
    ((), "serve"),
    (("serve-old", "myserve"), "serve"),
    (("serve",), "serve-2"),
    (("serve", "serve-2", "other", "serve-4"), "serve-3"),
])
def test_a_taken_name_yields_another_name(fake, taken, expected):
    names(fake, *taken)
    proc = run_cli(SCRIPT, "--name", "serve", env=fake.env())
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["container_name"] == expected
    assert out["container_name_collided"] is (expected != "serve")


def test_stopped_containers_count_and_docker_is_only_read(fake):
    # Only a listing that includes stopped containers shows the collision.
    fake.add("docker", 'case "$*" in *" -a"*|*" --all"*) echo serve;; esac')
    proc = run_cli(SCRIPT, "--name", "serve", env=fake.env())
    assert json.loads(proc.stdout)["container_name"] == "serve-2"
    assert fake.calls() and all(c.startswith("docker ps ") for c in fake.calls())


@pytest.mark.parametrize("docker", ["missing", "failing"])
def test_names_that_could_not_be_checked_are_said_to_be_unchecked(tmp_path, docker):
    fake = FakeBin(tmp_path)
    if docker == "failing":
        fake.add("docker", "echo 'cannot connect to the daemon' >&2; exit 1")
    proc = run_cli(SCRIPT, "--name", "serve", env=fake.env(only=True))
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["container_name"] == "serve"
    assert "docker" in out["container_name_note"]
    assert out["container_name_collided"] is None


def test_a_taken_name_is_never_handed_back(fake):
    taken = ["serve", *(f"serve-{n}" for n in range(2, 151))]
    names(fake, *taken)
    proc = run_cli(SCRIPT, "--name", "serve", env=fake.env())
    assert proc.returncode != 0 or json.loads(proc.stdout)["container_name"] not in taken


def test_exit_4_means_something_holds_the_port(fake):
    # 192.0.2.0/24 is reserved for documentation, so no local interface has it.
    proc = run_cli(SCRIPT, "--host", "192.0.2.1", "--port", "8000", env=fake.env())
    assert proc.returncode not in (0, 4)


@pytest.mark.parametrize("flag", ["--port", "--start-port"])
@pytest.mark.parametrize("port", ["0", "-1", "65536"])
def test_a_number_no_server_can_listen_on_is_refused(fake, flag, port):
    proc = run_cli(SCRIPT, flag, port, env=fake.env())
    assert proc.returncode == 2 and proc.stdout == ""
    assert "Traceback" not in proc.stderr and port in proc.stderr


def test_a_scan_stops_at_the_last_port(fake):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", 65535))
            s.listen()
        except OSError:
            pass  # held by someone else, which is just as busy
        proc = run_cli(SCRIPT, "--start-port", "65535", env=fake.env())
    assert proc.returncode == 2 and proc.stdout == ""
    assert "no free port" in proc.stderr
