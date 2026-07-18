## ADDED Requirements

### Requirement: Sandbox type display
The sidebar SHALL display the currently active sandbox type (Monty or Container) as a colored badge.

#### Scenario: View sandbox type
- **WHEN** the sandbox is active
- **THEN** the sidebar SHALL show "Monty" (green) or "Container" (blue) based on `Sandbox.active_sandbox_type`

#### Scenario: Sandbox type updates on upgrade
- **WHEN** the sandbox upgrades from Monty to Container
- **THEN** the sidebar badge SHALL update to "Container"

### Requirement: Resource limits display
The sidebar SHALL display the current resource limits: max duration, max memory, and max CPUs. Values SHALL update when changed via the settings panel.

#### Scenario: View resource limits
- **WHEN** the sandbox has resource limits configured
- **THEN** the sidebar SHALL show the current `max_duration_sec`, `max_memory_mb`, and `max_cpus` values

### Requirement: Workspace mount list
The sidebar SHALL list all workspace directories and files mounted into the sandbox.

#### Scenario: View workspace mounts
- **WHEN** workspace paths are configured
- **THEN** the sidebar SHALL list each path

#### Scenario: No workspace configured
- **WHEN** no workspace paths are configured
- **THEN** the sidebar SHALL display "None"

### Requirement: Read-only status indicator
The sidebar SHALL display the current read-only state and provide a toggle to switch between read-only and read-write mode.

#### Scenario: View read-only status
- **WHEN** the sandbox is in read-only mode
- **THEN** the sidebar SHALL show a "Read Only" badge

#### Scenario: Toggle read-only mode
- **WHEN** the user clicks the read-only toggle
- **THEN** `Sandbox.grant_write_access()` or `Sandbox.revoke_write_access()` SHALL be called and the display SHALL update

### Requirement: File changes display
The sidebar SHALL show files created, modified, or deleted in the most recent cell execution. If file change tracking is disabled, the sidebar SHALL display "Disabled".

#### Scenario: View file changes
- **WHEN** a cell executes with `track_file_changes=True`
- **THEN** the sidebar SHALL list added, modified, and deleted files from the latest `SandboxExecution.file_changes`

### Requirement: Execution stats
The sidebar SHALL display cumulative execution statistics: total cells executed and the duration of the most recent cell execution.

#### Scenario: View execution stats
- **WHEN** cells have been executed
- **THEN** the sidebar SHALL show the total number of executed cells and the duration of the latest execution

### Requirement: Sidebar collapsibility
The sidebar SHALL be collapsible. When collapsed, it SHALL show only a thin indicator bar. The user SHALL toggle it with a keybinding (Ctrl+B) or by clicking the toggle button.

#### Scenario: Toggle sidebar visibility
- **WHEN** the user presses Ctrl+B or clicks the toggle button
- **THEN** the sidebar SHALL expand or collapse
