# Spec Delta

## Purpose

Lets a human follow an agent run and make every gate decision from a browser, so critical checkpoints are easy to review and act on. The console holds no business rules and works only through the engine API.

## ADDED Requirements

### Requirement: Run overview
The console SHALL list existing runs, let the user select one, and show its change name, state, pending gate and branch.

#### Scenario: Selecting a run
- **WHEN** the user selects a run from the list
- **THEN** the console shows that run's state and, if one is pending, its gate

#### Scenario: No runs yet
- **WHEN** the engine has no runs
- **THEN** the console shows an empty state and the form to start a run

### Requirement: Start and continue runs
The console SHALL let the user start a run from a change name and intent, and start agent work on a run that is ready to continue.

#### Scenario: Start a run
- **WHEN** the user submits a valid change name and intent
- **THEN** the run is created through the engine and selected

#### Scenario: Continue after a decision
- **WHEN** a run is idle after a decision
- **THEN** the user can continue it and the console shows it as running

### Requirement: Gate review and decision
The console SHALL show the artifacts relevant to the pending gate and let the user approve or request changes, requiring a comment for request changes.

#### Scenario: Approve at the proposal gate
- **GIVEN** a run waiting at the proposal gate
- **WHEN** the user approves
- **THEN** the decision is sent to the engine and the console shows it recorded

#### Scenario: Request changes needs a comment
- **WHEN** the user chooses request changes with an empty comment
- **THEN** no decision is sent and the console asks for a comment

#### Scenario: Engine rejects a decision
- **WHEN** the engine answers a decision with a conflict
- **THEN** the console shows the engine's message and keeps the gate open

### Requirement: After-tests evidence
The console SHALL show test results and the code diff beside the after-tests decision, with failures stated in text, not by color alone.

#### Scenario: Failing tests
- **GIVEN** a run waiting at the after-tests gate with a non-zero test exit code
- **THEN** the console states that tests failed, shows the exit code and output, and shows the diff

### Requirement: Agent questions
The console SHALL show a pending agent question with its options and send the user's answer to the engine.

#### Scenario: Answer with an option
- **GIVEN** a run waiting for an answer with options
- **WHEN** the user picks an option and submits
- **THEN** the answer is sent and the console offers to continue the run

#### Scenario: Free-text answer
- **GIVEN** a pending question without options
- **WHEN** the user types an answer and submits
- **THEN** the answer is sent

### Requirement: Trace and history
The console SHALL show the run's trace in order with its scope statement, and the decision history, and SHALL refresh while the run is running.

#### Scenario: Live refresh
- **WHEN** a run is running
- **THEN** the trace and state update periodically without user action

#### Scenario: Scope is visible
- **WHEN** the trace is displayed
- **THEN** the console shows that it covers agent messages and actions, not internal reasoning

### Requirement: Thin client
The console SHALL NOT read the database, git, or the filesystem of the target repo, and SHALL NOT decide which gate is pending or whether a decision is allowed.

#### Scenario: Engine unreachable
- **WHEN** the engine API cannot be reached
- **THEN** the console shows a clear error with the API address and does not crash
