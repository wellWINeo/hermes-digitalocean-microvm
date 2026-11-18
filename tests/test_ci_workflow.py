from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_ci_is_offline_only_and_runs_package_tests_and_ruff() -> None:
    workflow_path = ROOT / ".github" / "workflows" / "offline.yml"
    assert workflow_path.is_file(), "offline CI workflow is missing"
    workflow = workflow_path.read_text()

    assert "permissions:" in workflow
    assert "contents: read" in workflow
    assert "uv build" in workflow
    assert "uv pip install --no-deps" in workflow
    assert "uv run pytest" in workflow
    assert "uv run ruff check src tests" in workflow
    assert "uv run ruff format --check src tests" in workflow
    assert "TMPDIR: ${{ github.workspace }}/.test-state" in workflow
    assert "TMP: ${{ github.workspace }}/.test-state" in workflow
    assert "TEMP: ${{ github.workspace }}/.test-state" in workflow
    assert "allow_network" not in workflow
    assert "allow_paid_operations" not in workflow
    assert "DO_TOKEN" not in workflow
    assert "live" not in workflow.lower()


def test_application_socket_guard_is_installed_for_every_pytest_run() -> None:
    conftest = (ROOT / "tests" / "conftest.py").read_text()
    assert "@pytest.fixture(autouse=True)" in conftest
    assert "deny_non_loopback_application_sockets" in conftest
    assert 'socket.socket, "connect", guarded_connect' in conftest
    assert 'socket, "create_connection", guarded_create_connection' in conftest
    assert 'socket, "getaddrinfo", guarded_getaddrinfo' in conftest
    assert "is_loopback" in conftest
