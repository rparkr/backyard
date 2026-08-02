"""Unit tests for ContainerSandbox with mocked runtime.

Mocks the container runtime, subprocess execution, and relay
communication so these tests can run without Docker/Podman.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch


from backyard import ContainerSandbox, SandboxExecution


class TestContainerSandboxInit:
    def test_default_init(self):
        sb = ContainerSandbox()
        assert sb.max_duration_sec == 10.0
        assert sb.max_memory_mb == 128
        assert sb.max_cpus == 1.0
        assert sb.enable_network is False
        assert sb.enable_package_cache is False
        assert sb.image_name == "backyard-sandbox"
        assert sb.container_id is None

    def test_init_with_network_enabled(self):
        sb = ContainerSandbox(enable_network=True)
        assert sb.enable_network is True

    def test_init_with_readonly(self):
        sb = ContainerSandbox(readonly=True)
        assert sb.readonly is True

    def test_init_with_custom_image(self):
        sb = ContainerSandbox(image_name="my-custom-image")
        assert sb.image_name == "my-custom-image"

    def test_init_zero_memory(self):
        sb = ContainerSandbox(max_memory_mb=0)
        assert sb.max_memory_mb == 0

    def test_init_none_memory(self):
        sb = ContainerSandbox(max_memory_mb=None)
        assert sb.max_memory_mb is None

    def test_init_with_cpus(self):
        sb = ContainerSandbox(max_cpus=4.0)
        assert sb.max_cpus == 4.0

    def test_init_with_package_cache(self):
        sb = ContainerSandbox(enable_package_cache=True)
        assert sb.enable_package_cache is True

    def test_workspace_setter_logs_warning_on_running(self, tmp_path):
        sb = ContainerSandbox()
        dirs, files = [tmp_path], []
        sb.workspace_dirs = dirs
        sb.input_files = files
        sb.container_id = "running"
        with patch("backyard.container_sandbox.logger.warning") as mock_warn:
            sb.workspace = [tmp_path / "new"]
            mock_warn.assert_called_once()


class TestContainerSandboxProperties:
    def test_max_duration_sec_setter(self):
        sb = ContainerSandbox(max_duration_sec=10)
        sb.max_duration_sec = 30
        assert sb.max_duration_sec == 30

    def test_max_memory_mb_setter_no_container(self):
        sb = ContainerSandbox(max_memory_mb=128)
        sb.max_memory_mb = 256
        assert sb.max_memory_mb == 256

    def test_max_memory_mb_setter_with_container(self):
        sb = ContainerSandbox(max_memory_mb=128)
        sb.container_id = "abc"
        with patch.object(sb, "update_resource_limits") as mock_update:
            sb.max_memory_mb = 256
            mock_update.assert_called_once_with(memory_mb=256)

    def test_max_cpus_setter_no_container(self):
        sb = ContainerSandbox(max_cpus=1.0)
        sb.max_cpus = 2.0
        assert sb.max_cpus == 2.0

    def test_max_cpus_setter_with_container(self):
        sb = ContainerSandbox(max_cpus=1.0)
        sb.container_id = "abc"
        with patch.object(sb, "update_resource_limits") as mock_update:
            sb.max_cpus = 2.0
            mock_update.assert_called_once_with(cpus=2.0)

    def test_enable_network_setter(self):
        sb = ContainerSandbox(enable_network=False)
        sb.enable_network = True
        assert sb.enable_network is True

    def test_enable_package_cache_setter(self):
        sb = ContainerSandbox(enable_package_cache=False)
        sb.enable_package_cache = True
        assert sb.enable_package_cache is True

    def test_image_name_setter(self):
        sb = ContainerSandbox(image_name="old")
        sb.image_name = "new"
        assert sb.image_name == "new"

    def test_readonly_setter(self):
        sb = ContainerSandbox(readonly=True)
        sb.readonly = False
        assert sb.readonly is False

    def test_readonly_setter_noop_when_same(self):
        sb = ContainerSandbox(readonly=True)
        with patch.object(sb, "_restart_container") as mock_restart:
            sb.readonly = True
            mock_restart.assert_not_called()

    def test_repr(self):
        sb = ContainerSandbox(max_duration_sec=5, max_memory_mb=64)
        r = repr(sb)
        assert "ContainerSandbox(" in r
        assert "max_duration_sec" in r
        assert "max_memory_mb" in r

    def test_workspace_property(self, tmp_path):
        sb = ContainerSandbox(workspace=[tmp_path])
        assert tmp_path in sb.workspace


class TestContainerSandboxReadonly:
    def test_grant_write_access_noop_when_not_readonly(self):
        sb = ContainerSandbox(readonly=False, max_duration_sec=1)
        with patch.object(sb, "_restart_container_sync") as mock_restart:
            sb.grant_write_access()
            mock_restart.assert_not_called()

    def test_grant_write_access_restarts_container(self):
        sb = ContainerSandbox(readonly=True, max_duration_sec=1)
        sb.container_id = "abc"
        with patch.object(sb, "_restart_container_sync") as mock_restart:
            sb.grant_write_access()
            assert sb.readonly is False
            mock_restart.assert_called_once()

    def test_revoke_write_access_noop_when_already_readonly(self):
        sb = ContainerSandbox(readonly=True, max_duration_sec=1)
        with patch.object(sb, "_restart_container_sync") as mock_restart:
            sb.revoke_write_access()
            mock_restart.assert_not_called()

    def test_revoke_write_access_restarts_container(self):
        sb = ContainerSandbox(readonly=False, max_duration_sec=1)
        sb.container_id = "abc"
        with patch.object(sb, "_restart_container_sync") as mock_restart:
            sb.revoke_write_access()
            assert sb.readonly is True
            mock_restart.assert_called_once()

    def test_grant_write_access_async(self):
        async def test():
            sb = ContainerSandbox(readonly=True, max_duration_sec=1)
            sb.container_id = "abc"
            with patch.object(
                sb, "_restart_container", new_callable=AsyncMock
            ) as mock_restart:
                await sb.grant_write_access_async()
                assert sb.readonly is False
                mock_restart.assert_called_once()

        asyncio.run(test())

    def test_revoke_write_access_async(self):
        async def test():
            sb = ContainerSandbox(readonly=False, max_duration_sec=1)
            sb.container_id = "abc"
            with patch.object(
                sb, "_restart_container", new_callable=AsyncMock
            ) as mock_restart:
                await sb.revoke_write_access_async()
                assert sb.readonly is True
                mock_restart.assert_called_once()

        asyncio.run(test())

    def test_grant_write_access_async_noop(self):
        async def test():
            sb = ContainerSandbox(readonly=False, max_duration_sec=1)
            with patch.object(
                sb, "_restart_container", new_callable=AsyncMock
            ) as mock_restart:
                await sb.grant_write_access_async()
                mock_restart.assert_not_called()

        asyncio.run(test())

    def test_revoke_write_access_async_noop(self):
        async def test():
            sb = ContainerSandbox(readonly=True, max_duration_sec=1)
            with patch.object(
                sb, "_restart_container", new_callable=AsyncMock
            ) as mock_restart:
                await sb.revoke_write_access_async()
                mock_restart.assert_not_called()

        asyncio.run(test())


class TestContainerSandboxRestart:
    def test_restart_container_restores_packages(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            sb.installed_packages = {"numpy", "pandas"}
            with (
                patch.object(sb, "_cleanup_container") as mock_cleanup,
                patch.object(
                    sb, "_start_container", new_callable=AsyncMock
                ) as mock_start,
                patch.object(
                    sb, "_install_packages", new_callable=AsyncMock
                ) as mock_install,
            ):
                mock_install.return_value = (True, "ok")
                await sb._restart_container()
                mock_cleanup.assert_called_once()
                mock_start.assert_called_once()
                mock_install.assert_called_once()
                installed_packages = set(mock_install.call_args[0][0])
                assert installed_packages == {"numpy", "pandas"}

        asyncio.run(test())

    def test_restart_container_no_packages(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            sb.installed_packages = set()
            with (
                patch.object(sb, "_cleanup_container"),
                patch.object(sb, "_start_container", new_callable=AsyncMock),
                patch.object(
                    sb, "_install_packages", new_callable=AsyncMock
                ) as mock_install,
            ):
                await sb._restart_container()
                mock_install.assert_not_called()

        asyncio.run(test())

    def test_restart_container_noop_when_no_id(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = None
            with (
                patch.object(sb, "_cleanup_container") as mock_cleanup,
            ):
                await sb._restart_container()
                mock_cleanup.assert_not_called()

        asyncio.run(test())


class TestContainerSandboxResourceLimits:
    def test_update_resource_limits_async_no_container(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = None
            with patch("asyncio.create_subprocess_exec") as mock_create:
                await sb.update_resource_limits_async(memory_mb=256)
                mock_create.assert_not_called()

        asyncio.run(test())

    def test_update_resource_limits_async_no_config_values(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1, max_memory_mb=None, max_cpus=None)
            sb.container_id = "abc"
            with patch("asyncio.create_subprocess_exec") as mock_create:
                await sb.update_resource_limits_async()
                mock_create.assert_not_called()

        asyncio.run(test())

    def test_update_resource_limits_async_success(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            mock_proc = AsyncMock()
            mock_proc.communicate.return_value = (b"", b"")
            mock_proc.returncode = 0
            with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
                await sb.update_resource_limits_async(memory_mb=256, cpus=2.0)
                assert sb.config.max_memory_mb == 256
                assert sb.config.max_cpus == 2.0

        asyncio.run(test())

    def test_update_resource_limits_sync(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.container_id = "abc"
        with patch.object(
            sb, "update_resource_limits_async", new_callable=AsyncMock
        ) as mock_async:
            sb.update_resource_limits(memory_mb=256)
            mock_async.assert_called_once_with(memory_mb=256, cpus=None)


class TestContainerSandboxRunMocked:
    def test_run_sync_delegates_to_async(self):
        sb = ContainerSandbox(max_duration_sec=1, max_memory_mb=128)
        with patch.object(sb, "run_async", new_callable=AsyncMock) as mock_async:
            mock_async.return_value = SandboxExecution(
                stdout="42", stderr="", is_valid_python=True, exit_code=0
            )
            result = sb.run("1 + 1")
            assert result.stdout == "42"
            mock_async.assert_called_once()

    def test_ping_no_container(self):
        sb = ContainerSandbox()
        assert sb.ping() is False

    def test_ping_no_relay(self):
        sb = ContainerSandbox()
        sb.container_id = "abc"
        sb._relay_proc = None
        assert sb.ping() is False

    def test_reset_session_no_container(self):
        sb = ContainerSandbox()
        sb.reset_session()

    def test_reset_session_calls_send_request(self):
        sb = ContainerSandbox()
        sb.container_id = "abc"
        with patch.object(sb, "_send_request", new_callable=AsyncMock) as mock_req:
            sb.reset_session()
            mock_req.assert_called_once_with({"type": "reset"}, timeout=5)


class TestContainerSandboxLifecycle:
    def test_close_noop_when_no_container(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.close()
        assert sb.container_id is None

    def test_close_async_noop_when_no_container(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            await sb.close_async()
            assert sb.container_id is None

        asyncio.run(test())

    def test_context_manager(self):
        with ContainerSandbox(max_duration_sec=1) as sb:
            assert sb is not None

    def test_async_context_manager(self):
        async def test():
            async with ContainerSandbox(max_duration_sec=1) as sb:
                assert sb is not None

        asyncio.run(test())

    def test_del_does_not_raise(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.__del__()

    def test_cleanup_at_exit(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.container_id = "abc"
        with patch.object(sb, "close") as mock_close:
            sb._cleanup_at_exit()
            mock_close.assert_called_once()


class TestContainerSandboxExternalFunctions:
    """Test external function serialization in container sandbox."""

    def test_lambda_external_function_does_not_crash(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.container_id = "abc"
        mock_proc = AsyncMock()
        mock_proc.communicate = AsyncMock(return_value=(b"42\n", b""))
        mock_proc.returncode = 0
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock()
        with (
            patch.object(
                sb, "_relay_exchange", new_callable=AsyncMock
            ) as mock_exchange,
            patch.object(sb, "_wait_for_daemon"),
            patch.object(sb, "_ensure_image"),
        ):
            sb._relay_proc = mock_proc
            mock_exchange.return_value = {"success": True, "stdout": "42", "result": 42}
            result = sb.run(
                "1 + 1",
                external_functions={"fn": lambda x: x * 2},
            )
            assert result.success is True

    def test_builtin_external_function_does_not_crash(self):
        sb = ContainerSandbox(max_duration_sec=1)
        sb.container_id = "abc"
        mock_proc = AsyncMock()
        mock_proc.communicate = AsyncMock(return_value=(b"42\n", b""))
        mock_proc.returncode = 0
        mock_proc.kill = MagicMock()
        mock_proc.wait = AsyncMock()
        with (
            patch.object(
                sb, "_relay_exchange", new_callable=AsyncMock
            ) as mock_exchange,
            patch.object(sb, "_wait_for_daemon"),
            patch.object(sb, "_ensure_image"),
        ):
            sb._relay_proc = mock_proc
            mock_exchange.return_value = {"success": True, "stdout": "42", "result": 42}
            result = sb.run(
                "1 + 1",
                external_functions={"print_fn": print},
            )
            assert result.success is True


class TestContainerSandboxOomDetection:
    """Tests for OOM kill detection (inspect flag + cgroup fallback)."""

    def test_no_container_id_returns_false(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            assert await sb._was_container_oom_killed() is False

        asyncio.run(test())

    def test_inspect_flag_true_skips_cgroup_check(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            with (
                patch.object(
                    sb,
                    "_container_state_oom_killed",
                    new_callable=AsyncMock,
                    return_value=True,
                ),
                patch.object(
                    sb,
                    "_container_cgroup_oom_killed",
                    new_callable=AsyncMock,
                ) as mock_cgroup,
            ):
                assert await sb._was_container_oom_killed() is True
                mock_cgroup.assert_not_called()

        asyncio.run(test())

    def test_inspect_flag_false_falls_back_to_cgroup_counter(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            with (
                patch.object(
                    sb,
                    "_container_state_oom_killed",
                    new_callable=AsyncMock,
                    return_value=False,
                ),
                patch.object(
                    sb,
                    "_container_cgroup_oom_killed",
                    new_callable=AsyncMock,
                    return_value=True,
                ) as mock_cgroup,
            ):
                assert await sb._was_container_oom_killed() is True
                mock_cgroup.assert_called_once_with("abc")

        asyncio.run(test())

    def test_inspect_flag_parsing(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            sb.container_id = "abc"
            for raw, expected in [(b"true\n", True), (b"false\n", False)]:
                mock_proc = AsyncMock()
                mock_proc.communicate = AsyncMock(return_value=(raw, b""))
                with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
                    assert await sb._container_state_oom_killed("abc") is expected

        asyncio.run(test())

    def test_cgroup_events_with_oom_kill(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            mock_proc = AsyncMock()
            mock_proc.communicate = AsyncMock(
                return_value=(b"oom 0\noom_kill 1\noom_group_kill 0\n", b"")
            )
            with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
                assert await sb._container_cgroup_oom_killed("abc") is True

        asyncio.run(test())

    def test_cgroup_events_without_oom_kill(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            mock_proc = AsyncMock()
            mock_proc.communicate = AsyncMock(
                return_value=(b"oom 0\noom_kill 0\n", b"")
            )
            with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
                assert await sb._container_cgroup_oom_killed("abc") is False

        asyncio.run(test())

    def test_cgroup_events_missing_file(self):
        async def test():
            sb = ContainerSandbox(max_duration_sec=1)
            mock_proc = AsyncMock()
            mock_proc.communicate = AsyncMock(return_value=(b"", b"cat: error"))
            with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
                assert await sb._container_cgroup_oom_killed("abc") is False

        asyncio.run(test())
