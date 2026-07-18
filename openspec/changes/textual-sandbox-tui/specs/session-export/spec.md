## ADDED Requirements

### Requirement: Export all cells as .py
The system SHALL provide an "Export" action (Ctrl+E) that saves all executed cell code to a `.py` file. Each cell SHALL be separated by a comment indicating the cell number and a blank line.

#### Scenario: Export with cells
- **WHEN** the user presses Ctrl+E and there are executed cells
- **THEN** the system SHALL prompt for a file path and write a `.py` file containing all cell code, with each cell separated by `# --- Cell N ---` comments

#### Scenario: Export with no cells
- **WHEN** the user presses Ctrl+E and there are no executed cells
- **THEN** the system SHALL notify the user that there is no code to export

### Requirement: File save dialog
The system SHALL use a Textual `Input` dialog or a simple path input to let the user specify the export file path. The default path SHALL be `sandbox_session.py` in the current working directory.

#### Scenario: Save with default path
- **WHEN** the user accepts the default export path
- **THEN** the file SHALL be written as `sandbox_session.py` in the current working directory

#### Scenario: Save with custom path
- **WHEN** the user enters a custom file path
- **THEN** the file SHALL be written to the specified path

### Requirement: Export confirmation
After a successful export, the system SHALL display a confirmation notification showing the file path where the code was saved.

#### Scenario: Export success notification
- **WHEN** the export completes successfully
- **THEN** a notification SHALL appear briefly showing the export path
