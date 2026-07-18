## ADDED Requirements

### Requirement: Cell-based code input
The system SHALL provide a multi-line text input area for entering Python code in each cell. The input area SHALL support Python syntax highlighting via Textual's `TextArea` widget. The current cell SHALL be the only editable cell.

#### Scenario: User types code in current cell
- **WHEN** the user types Python code into the current cell's text input
- **THEN** the code SHALL be displayed with Python syntax highlighting

#### Scenario: Last cell always writable
- **WHEN** a new cell is created after execution
- **THEN** the new cell SHALL be editable and focused

### Requirement: Shift+Enter execution
Pressing Shift+Enter on the current cell SHALL execute the code in the sandbox. During execution, a loading indicator SHALL be displayed on the cell. After execution completes, the cell SHALL become read-only and a new empty cell SHALL be appended below.

#### Scenario: Execute valid code
- **WHEN** the user presses Shift+Enter with valid Python code
- **THEN** the code SHALL execute in the sandbox, the cell SHALL become read-only, and a new empty cell SHALL appear below

#### Scenario: Execute during pending execution
- **WHEN** the user presses Shift+Enter while a cell is already executing
- **THEN** the input SHALL be ignored and the user SHALL be notified that execution is in progress

### Requirement: Read-only history cells
All executed cells SHALL become read-only. The code text SHALL remain visible with syntax highlighting but SHALL NOT be editable. The user SHALL be able to select and copy text from any cell.

#### Scenario: Cell becomes read-only after execution
- **WHEN** a cell finishes execution
- **THEN** its code input SHALL become read-only and display with muted styling

#### Scenario: Copy code from history
- **WHEN** the user selects text in a read-only cell
- **THEN** the text SHALL be selectable and copyable via standard terminal selection

### Requirement: Infinite scrollback
The system SHALL support an unlimited number of cells. Older cells SHALL scroll out of view as new cells are added. The scroll position SHALL automatically follow the latest cell after execution.

#### Scenario: New cells scroll into view
- **WHEN** a new cell is created after execution
- **THEN** the view SHALL auto-scroll to show the new cell

### Requirement: Up-arrow code recall
When the current cell is empty and the user presses the up arrow key, the code from the most recent executed cell SHALL be copied into the current cell's input area. This SHALL NOT modify the previous cell.

#### Scenario: Recall last cell code
- **WHEN** the current cell is empty and the user presses up arrow
- **THEN** the code from the most recent executed cell SHALL appear in the current cell's input area

### Requirement: Clear session
The system SHALL provide a clear action that removes all cells and resets the sandbox session state. The user SHALL be prompted for confirmation before clearing.

#### Scenario: Clear confirmed
- **WHEN** the user triggers clear and confirms
- **THEN** all cells SHALL be removed, a single empty cell SHALL be shown, and `Sandbox.clear()` SHALL be called

#### Scenario: Clear cancelled
- **WHEN** the user triggers clear and cancels the confirmation
- **THEN** no changes SHALL be made to the session
