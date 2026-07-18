from __future__ import annotations

from pathlib import Path
from typing import Any

from backyard import Sandbox
from backyard.types import SandboxExecution, SandboxType


class SandboxManager:
    def __init__(
        self,
        max_duration_sec: float = 10.0,
        max_memory_mb: int = 128,
        max_cpus: float = 1.0,
        enable_network: bool = False,
        enable_package_cache: bool = False,
        image_name: str | None = None,
        workspace: list[Path | str] | None = None,
        track_file_changes: bool = True,
        require_container: bool = False,
        allow_upgrade_to_container: bool = True,
        readonly: bool = True,
    ) -> None:
        self._sandbox = Sandbox(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            max_cpus=max_cpus,
            enable_network=enable_network,
            enable_package_cache=enable_package_cache,
            image_name=image_name,
            workspace=workspace,
            track_file_changes=track_file_changes,
            require_container=require_container,
            allow_upgrade_to_container=allow_upgrade_to_container,
            readonly=readonly,
        )
        self._is_executing = False

    @property
    def sandbox(self) -> Sandbox:
        return self._sandbox

    @property
    def is_executing(self) -> bool:
        return self._is_executing

    async def execute_code(self, code: str, **kwargs: Any) -> SandboxExecution:
        self._is_executing = True
        try:
            return await self._sandbox.run_async(code, **kwargs)
        finally:
            self._is_executing = False

    def clear(self) -> None:
        self._sandbox.clear()

    @property
    def active_sandbox_type(self) -> SandboxType | None:
        return self._sandbox.active_sandbox_type

    @property
    def history(self) -> list[SandboxExecution]:
        return list(self._sandbox.history)

    @property
    def max_duration_sec(self) -> float | None:
        return self._sandbox.max_duration_sec

    @max_duration_sec.setter
    def max_duration_sec(self, value: float | None) -> None:
        self._sandbox.max_duration_sec = value

    @property
    def max_memory_mb(self) -> int | None:
        return self._sandbox.max_memory_mb

    @max_memory_mb.setter
    def max_memory_mb(self, value: int | None) -> None:
        self._sandbox.max_memory_mb = value

    @property
    def max_cpus(self) -> float | None:
        return self._sandbox.max_cpus

    @max_cpus.setter
    def max_cpus(self, value: float | None) -> None:
        self._sandbox.max_cpus = value

    @property
    def enable_network(self) -> bool | None:
        return self._sandbox.enable_network

    @enable_network.setter
    def enable_network(self, value: bool | None) -> None:
        self._sandbox.enable_network = value

    @property
    def enable_package_cache(self) -> bool | None:
        return self._sandbox.enable_package_cache

    @enable_package_cache.setter
    def enable_package_cache(self, value: bool | None) -> None:
        self._sandbox.enable_package_cache = value

    @property
    def image_name(self) -> str | None:
        return self._sandbox.image_name

    @image_name.setter
    def image_name(self, value: str | None) -> None:
        if value is not None:
            self._sandbox.image_name = value

    @property
    def workspace(self) -> list[Path]:
        return list(self._sandbox.workspace)

    @workspace.setter
    def workspace(self, paths: list[Path | str]) -> None:
        self._sandbox.workspace = paths

    @property
    def readonly(self) -> bool:
        return self._sandbox.readonly

    @readonly.setter
    def readonly(self, value: bool) -> None:
        self._sandbox.readonly = value

    @property
    def track_file_changes(self) -> bool:
        return self._sandbox.track_file_changes
