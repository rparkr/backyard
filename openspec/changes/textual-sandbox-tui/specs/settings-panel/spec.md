## ADDED Requirements

### Requirement: Settings modal
The system SHALL provide a modal settings screen accessible via a keybinding (Ctrl+S) or menu button. The modal SHALL overlay the main notebook interface and SHALL be dismissible with Escape.

#### Scenario: Open settings modal
- **WHEN** the user presses Ctrl+S or clicks the settings button
- **THEN** a modal settings screen SHALL overlay the notebook interface

#### Scenario: Close settings modal
- **WHEN** the user presses Escape while the settings modal is open
- **THEN** the modal SHALL close without applying changes

### Requirement: Timeout configuration
The settings panel SHALL provide an input field for `max_duration_sec`. The value SHALL be a positive number. Invalid input SHALL be rejected with an inline error message.

#### Scenario: Set valid timeout
- **WHEN** the user enters a positive number (e.g., "30.0") and confirms
- **THEN** `Sandbox.max_duration_sec` SHALL be updated to the entered value

#### Scenario: Set invalid timeout
- **WHEN** the user enters a non-positive or non-numeric value
- **THEN** the field SHALL show an inline validation error and the value SHALL NOT be applied

### Requirement: Memory configuration
The settings panel SHALL provide an input field for `max_memory_mb`. The value SHALL be a positive integer. Invalid input SHALL be rejected with an inline error message.

#### Scenario: Set valid memory limit
- **WHEN** the user enters a positive integer (e.g., "256") and confirms
- **THEN** `Sandbox.max_memory_mb` SHALL be updated

### Requirement: CPU configuration
The settings panel SHALL provide an input field for `max_cpus`. The value SHALL be a positive number. This applies only to the container backend.

#### Scenario: Set CPU limit
- **WHEN** the user enters a positive number (e.g., "2.0") and confirms
- **THEN** `Sandbox.max_cpus` SHALL be updated

### Requirement: Network toggle
The settings panel SHALL provide a toggle for `enable_network`. This applies only to the container backend.

#### Scenario: Toggle network access
- **WHEN** the user toggles the network switch and confirms
- **THEN** `Sandbox.enable_network` SHALL be updated

### Requirement: Package cache toggle
The settings panel SHALL provide a toggle for `enable_package_cache`. This applies only to the container backend.

#### Scenario: Toggle package cache
- **WHEN** the user toggles the package cache switch and confirms
- **THEN** `Sandbox.enable_package_cache` SHALL be updated

### Requirement: Container image selection
The settings panel SHALL provide a text input for `image_name`. This applies only to the container backend.

#### Scenario: Set container image
- **WHEN** the user enters a container image name (e.g., "python:3.12") and confirms
- **THEN** `Sandbox.image_name` SHALL be updated

### Requirement: Workspace paths configuration
The settings panel SHALL provide an input for workspace paths. Paths SHALL be entered as a comma-separated or newline-separated list.

#### Scenario: Set workspace paths
- **WHEN** the user enters one or more file paths and confirms
- **THEN** `Sandbox.workspace` SHALL be updated with the normalized paths

### Requirement: Apply and cancel
The settings modal SHALL have "Apply" and "Cancel" buttons. Apply SHALL validate and apply all changes. Cancel SHALL discard all changes and close the modal.

#### Scenario: Apply settings
- **WHEN** the user clicks "Apply" with valid values
- **THEN** all settings SHALL be applied to the Sandbox instance and the modal SHALL close

#### Scenario: Cancel settings
- **WHEN** the user clicks "Cancel"
- **THEN** all changes SHALL be discarded and the modal SHALL close

### Requirement: Factory reset
The settings modal SHALL provide a "Reset to Defaults" button that restores all fields to the sandbox's default configuration.

#### Scenario: Reset to defaults
- **WHEN** the user clicks "Reset to Defaults"
- **THEN** all config fields SHALL be reset to their default values (timeout=10.0, memory=128, CPUs=1.0, network=False, cache=False)
