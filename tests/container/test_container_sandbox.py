import pathlib
import textwrap

import pytest

from backyard import ContainerSandbox, SandboxExecution


@pytest.fixture(scope="session")
def sandbox():
    sb = ContainerSandbox(max_duration_sec=10, max_memory_mb=128)
    yield sb
    sb.close()


@pytest.fixture
def sandbox_low_memory():
    sb = ContainerSandbox(max_duration_sec=10, max_memory_mb=32)
    yield sb
    sb.close()


def test_simple_execution(sandbox: ContainerSandbox):
    code = "print('Hello World')"
    result = sandbox.run(code)
    assert isinstance(result, SandboxExecution)
    assert "Hello World" in result.stdout
    assert result.success is True
    assert not result.timed_out


@pytest.mark.network
def test_dependency_installation():
    """Test that PyPI packages can be installed inside the container."""
    import urllib.request

    try:
        urllib.request.urlopen("https://pypi.org", timeout=3)
    except Exception:
        pytest.skip("PyPI is not reachable — skipping dependency installation test")

    sandbox_nw = ContainerSandbox(enable_network=True, max_duration_sec=60)
    try:
        code = "import tqdm; print('tqdm imported')"
        result = sandbox_nw.run(code)
        assert result.success is True, f"Install failed: {result.stderr}"
        assert "tqdm imported" in result.stdout
    finally:
        sandbox_nw.close()


def test_timeout(sandbox: ContainerSandbox):
    # Set a very short timeout for this test
    code = "import time; time.sleep(5)"
    # Standardized API: override max_duration_sec in run()
    result = sandbox.run(code, max_duration_sec=1)
    assert result.failed is True
    assert result.timed_out is True
    assert result.exit_code == 124


def test_memory_limit(sandbox_low_memory: ContainerSandbox):
    # Allocate more than 32MB
    code = "x = ' ' * (1024 * 1024 * 64)"  # 64 MB string
    result = sandbox_low_memory.run(code)
    # Check if memory limit was hit
    assert result.failed is True
    assert result.memory_limit_hit is True
    assert result.exit_code == 137


def test_syntax_error(sandbox: ContainerSandbox):
    code = "if True: print('broken syntax'"  # Missing closing parenthesis
    result = sandbox.run(code)
    assert result.failed is True
    assert result.is_valid_python is False
    # SandboxShell emulates IPython's behavior of detecting incomplete input
    # (unlike the standard Python REPL, which fails on formatting differences).
    # The _IncompleteInputError name was ported from IPython to convey the
    # same meaning — it is raised when code is truncated (e.g. bare `if True:`).
    assert any(x in result.stderr for x in ["SyntaxError", "_IncompleteInputError"])


def test_disable_network(sandbox: ContainerSandbox):
    # Default is enable_network=False (network disabled)
    code = (
        "import urllib.request; urllib.request.urlopen('https://google.com', timeout=1)"
    )
    result = sandbox.run(code)
    assert result.failed is True
    # Should fail with a network error/timeout since network is 'none'
    assert any(
        x in result.stderr
        for x in ["URLError", "Temporary failure", "timeout", "Network is unreachable"]
    )


def test_input_files_mount(tmp_path: pathlib.Path):
    # Create a dummy file
    test_file = tmp_path / "data.txt"
    test_file.write_text("hello from host")

    # workspace paths are mounted at __init__ time
    sb = ContainerSandbox(max_duration_sec=10, max_memory_mb=128, workspace=[test_file])
    try:
        code = "with open('data.txt', 'r') as f: print(f.read())"
        result = sb.run(code)
        assert result.success is True
        assert "hello from host" in result.stdout
    finally:
        sb.close()


def test_env_vars(sandbox: ContainerSandbox):
    code = "import os; print(os.environ.get('MY_VAR'))"
    result = sandbox.run(code, env_vars={"MY_VAR": "secret_value"})

    assert result.success is True
    assert "secret_value" in result.stdout


def test_external_functions(sandbox: ContainerSandbox):
    """Test that external_functions are correctly included in container execution."""

    def my_helper(x: int) -> int:
        return x * 2

    code = "print(my_helper(5))"
    result = sandbox.run(code, external_functions={"my_helper": my_helper})

    assert result.success is True
    assert "10" in result.stdout


def test_external_functions_multiple(sandbox: ContainerSandbox):
    """Test multiple external functions in container execution."""

    def add(a: int, b: int) -> int:
        return a + b

    def multiply(a: int, b: int) -> int:
        return a * b

    code = "print(add(2, 3)); print(multiply(4, 5))"
    result = sandbox.run(code, external_functions={"add": add, "multiply": multiply})

    assert result.success is True
    assert "5" in result.stdout
    assert "20" in result.stdout


def test_external_functions_with_complex_code(sandbox: ContainerSandbox):
    """Test external functions with more complex code logic."""

    def process_data(items: list[int]) -> int:
        return sum(items)

    code = textwrap.dedent(
        """
        data = [1, 2, 3, 4, 5]
        result = process_data(data)
        print(f'Sum is {result}')
        """
    )
    result = sandbox.run(code, external_functions={"process_data": process_data})

    assert result.success is True
    assert "Sum is 15" in result.stdout


def test_ping_before_start_returns_false():
    """ping() returns False before the container is started."""
    sb = ContainerSandbox()
    try:
        assert sb.ping() is False
    finally:
        sb.close()


def test_ping_after_execution_returns_true(sandbox: ContainerSandbox):
    """ping() returns True after a successful execution (container running)."""
    sandbox.run("print('warmup')")
    assert sandbox.ping() is True


def test_update_resource_limits_on_running_container(sandbox: ContainerSandbox):
    """update_resource_limits() can adjust memory/cpu on a running container."""
    sandbox.run("print('warmup')")
    original = sandbox.max_memory_mb or 128
    new_memory = original * 2
    sandbox.update_resource_limits(memory_mb=new_memory)
    assert sandbox.max_memory_mb == new_memory


def test_setter_applies_limit_on_running_container(sandbox: ContainerSandbox):
    """Setting max_memory_mb on a running container applies the change."""
    sandbox.run("print('warmup')")
    original = sandbox.max_memory_mb or 128
    sandbox.max_memory_mb = original * 2
    assert sandbox.max_memory_mb == original * 2


def test_ping_returns_false_after_close(sandbox: ContainerSandbox):
    """ping() returns False after the container is closed."""
    sandbox.run("print('warmup')")
    assert sandbox.ping() is True
    sandbox.close()
    assert sandbox.ping() is False
