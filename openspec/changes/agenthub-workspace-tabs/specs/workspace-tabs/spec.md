## ADDED Requirements

### Requirement: Arrange Session views
The workbench SHALL allow one instance of each Session view in a movable tab strip
and let the user arrange the views into independently scrollable panes.

#### Scenario: Arrange and restore
- **WHEN** the user reorders, closes, reopens or docks a tab at an edge or in the center
- **THEN** each view appears at most once and actions retain the selected Session
- **AND** controls allow splits, merging, keyboard sizing, reset and cancellation without a drag

#### Scenario: Protect reading and session state
- **WHEN** the layout changes, the window shrinks or another Session is opened
- **THEN** the workbench preserves one composer, conversation scroll and task evidence
- **AND** a narrow area shows one selected view without destroying the saved arrangement
- **AND** only validated layout metadata is restored for the same workspace and Session
