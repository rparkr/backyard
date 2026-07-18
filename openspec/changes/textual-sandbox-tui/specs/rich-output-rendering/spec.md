## ADDED Requirements

### Requirement: Plain text output
The system SHALL render execution `stdout`, `stderr`, and simple result values (str, int, float, bool, None) as plain text below the cell's code input.

#### Scenario: Render stdout
- **WHEN** a cell produces stdout output
- **THEN** the stdout text SHALL be displayed below the code input

#### Scenario: Render stderr
- **WHEN** a cell produces stderr output
- **THEN** the stderr text SHALL be displayed with a distinct color (e.g., yellow or red)

#### Scenario: Render simple result
- **WHEN** a cell's result is a string, number, boolean, or None
- **THEN** the value SHALL be displayed as formatted text

### Requirement: Dict rendering as Tree
When the cell result is a `dict`, the system SHALL render it as a Textual `Tree` widget. Nested dicts SHALL be rendered as collapsible tree branches. List values SHALL be rendered as numbered child nodes.

#### Scenario: Render flat dict
- **WHEN** the cell result is `{"key": "value", "number": 42}`
- **THEN** a Tree widget SHALL display each key-value pair as a leaf node

#### Scenario: Render nested dict
- **WHEN** the cell result is `{"outer": {"inner": "value"}}`
- **THEN** the Tree widget SHALL show "outer" as a collapsible branch containing "inner"

### Requirement: DataFrame rendering as DataTable
When the cell result is a `pandas.DataFrame`, the system SHALL render it as a Textual `DataTable` widget. Column names SHALL be the header row. Data SHALL be truncated to the first 100 rows if the DataFrame is larger.

#### Scenario: Render small DataFrame
- **WHEN** the cell result is a DataFrame with fewer than 100 rows
- **THEN** a DataTable widget SHALL display all rows with column headers

#### Scenario: Render large DataFrame
- **WHEN** the cell result is a DataFrame with more than 100 rows
- **THEN** a DataTable widget SHALL display the first 100 rows with a "Showing first 100 rows" notice

### Requirement: List rendering
When the cell result is a `list`, the system SHALL render it as a numbered list or as a DataTable with a single column. Nested lists SHALL be rendered recursively.

#### Scenario: Render flat list
- **WHEN** the cell result is `[1, 2, 3]`
- **THEN** the list SHALL be displayed as a vertical numbered list or single-column DataTable

### Requirement: Error output formatting
When execution fails, the system SHALL display errors prominently below the cell. The error message SHALL include the error type and message. `SandboxExecution.errors` SHALL be rendered if present.

#### Scenario: Render execution error
- **WHEN** a cell execution fails
- **THEN** the error type and message SHALL be displayed with a distinct visual style (e.g., red background or border)

### Requirement: No result display
When the cell result is `None` and there is no stdout/stderr, the system SHALL display nothing (no output section).

#### Scenario: Empty output
- **WHEN** a cell executes code like `x = 1` (no result, no print)
- **THEN** no output section SHALL be displayed for that cell
