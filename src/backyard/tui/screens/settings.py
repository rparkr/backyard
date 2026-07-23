from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Switch, Static


class SettingsModal(ModalScreen[None]):
    DEFAULT_CSS = """
    SettingsModal {
        align: center top;
        background: $surface 80%;
    }
    SettingsModal > #settings-dialog {
        width: 100%;
        height: auto;
        max-height: 80%;
        padding: 0 2;
        margin: 0;
        background: $surface;
        border: thick $primary;
        overflow-y: auto;
    }
    SettingsModal .field-row {
        height: auto;
        margin: 0;
        padding: 0;
        align-vertical: middle;
    }
    SettingsModal .field-label {
        width: auto;
        min-width: 16;
        padding: 0 1;
        text-style: bold;
    }
    SettingsModal .field-input {
        width: 1fr;
    }
    SettingsModal #settings-buttons {
        height: auto;
        margin: 1 0 0 0;
    }
    SettingsModal #settings-buttons Button {
        margin: 0 1 0 0;
    }
    SettingsModal .inline-error {
        color: $error;
        margin: 0 0 0 16;
    }
    """

    def __init__(self, sandbox_manager: Any) -> None:
        super().__init__()
        self._sm = sandbox_manager

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-dialog"):
            yield Static("[bold]Sandbox Settings[/]", id="settings-title")

            with Horizontal(classes="field-row"):
                yield Label("Timeout (sec)", classes="field-label")
                yield Input(
                    value=str(self._sm.max_duration_sec or 10.0),
                    id="input-duration",
                    type="number",
                    classes="field-input",
                )

            with Horizontal(classes="field-row"):
                yield Label("Memory (MB)", classes="field-label")
                yield Input(
                    value=str(self._sm.max_memory_mb or 128),
                    id="input-memory",
                    type="integer",
                    classes="field-input",
                )

            with Horizontal(classes="field-row"):
                yield Label("CPUs", classes="field-label")
                yield Input(
                    value=str(self._sm.max_cpus or 1.0),
                    id="input-cpus",
                    type="number",
                    classes="field-input",
                )

            with Horizontal(classes="field-row"):
                yield Label("Network", classes="field-label")
                yield Switch(
                    value=self._sm.enable_network or False, id="switch-network"
                )

            with Horizontal(classes="field-row"):
                yield Label("Package Cache", classes="field-label")
                yield Switch(
                    value=self._sm.enable_package_cache or False, id="switch-cache"
                )

            with Horizontal(classes="field-row"):
                yield Label("Read-only", classes="field-label")
                yield Switch(value=self._sm.readonly or False, id="switch-readonly")

            with Horizontal(classes="field-row"):
                yield Label("Workspace Paths", classes="field-label")
                yield Input(
                    value=", ".join(str(p) for p in self._sm.workspace),
                    id="input-workspace",
                    placeholder="/path/to/project",
                    classes="field-input",
                )

            with Horizontal(id="settings-buttons"):
                yield Button("Apply", variant="primary", id="btn-apply")
                yield Button("Cancel", id="btn-cancel")
                yield Button("Reset to Defaults", id="btn-reset")

    def key_escape(self) -> None:
        self.dismiss()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-cancel":
            self.dismiss()
        elif event.button.id == "btn-apply":
            self._apply_settings()
        elif event.button.id == "btn-reset":
            self._reset_defaults()

    def _get_input_value(self, input_id: str, default: str = "") -> str:
        widget = self.query_one(f"#{input_id}", Input)
        return widget.value.strip() or default

    def _apply_settings(self) -> None:
        valid = True

        duration_str = self._get_input_value("input-duration", "10.0")
        try:
            duration = float(duration_str)
            if duration <= 0:
                valid = False
            else:
                self._sm.max_duration_sec = duration
        except ValueError:
            valid = False

        memory_str = self._get_input_value("input-memory", "128")
        try:
            memory = int(memory_str)
            if memory <= 0:
                valid = False
            else:
                self._sm.max_memory_mb = memory
        except ValueError:
            valid = False

        cpus_str = self._get_input_value("input-cpus", "1.0")
        try:
            cpus = float(cpus_str)
            if cpus <= 0:
                valid = False
            else:
                self._sm.max_cpus = cpus
        except ValueError:
            valid = False

        network = self.query_one("#switch-network", Switch).value
        self._sm.enable_network = network

        cache = self.query_one("#switch-cache", Switch).value
        self._sm.enable_package_cache = cache

        readonly = self.query_one("#switch-readonly", Switch).value
        self._sm.readonly = readonly

        workspace_str = self._get_input_value("input-workspace")
        if workspace_str:
            import pathlib

            paths = [
                pathlib.Path(p.strip()) for p in workspace_str.split(",") if p.strip()
            ]
            if paths:
                self._sm.workspace = paths

        if valid:
            self.dismiss()

    def _reset_defaults(self) -> None:
        import pathlib

        self.query_one("#input-duration", Input).value = "10.0"
        self.query_one("#input-memory", Input).value = "128"
        self.query_one("#input-cpus", Input).value = "1.0"
        self.query_one("#switch-network", Switch).value = False
        self.query_one("#switch-cache", Switch).value = False
        self.query_one("#switch-readonly", Switch).value = True
        self.query_one("#input-workspace", Input).value = str(pathlib.Path.cwd())
