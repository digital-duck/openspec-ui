# agent-runner Specification

## Purpose

Runs OpenSpec and the coding agent headlessly against a target repository in an isolated workspace, and exposes the agent's activity as structured events, without tying the rest of the system to one agent.

## Requirements

### Requirement: Isolated workspace per run
The system SHALL execute each run in its own git worktree of the target repository and SHALL NOT modify the target repository's working tree directly.

#### Scenario: Run starts in a worktree
- **WHEN** a run starts for a change
- **THEN** a dedicated worktree and branch exist for that run and all agent file edits happen there

#### Scenario: Original checkout untouched
- **WHEN** a run edits files
- **THEN** the user's original working tree has no new modifications

### Requirement: Headless agent execution
The system SHALL run Claude Code non-interactively and parse its streamed output into typed events (message, tool call, file edit, question, error, finished).

#### Scenario: Events are streamed
- **WHEN** the agent produces output during a stage
- **THEN** each item is exposed as a typed event in order, available to clients while the stage is still running

#### Scenario: Malformed output
- **WHEN** the agent emits output that cannot be parsed
- **THEN** the system records an error event with the raw text and does not crash the run

### Requirement: Single runner interface
The system SHALL reach the agent only through one runner interface so that the agent implementation can be replaced without changing gate or audit behavior.

#### Scenario: Fake runner in tests
- **WHEN** the engine is configured with a scripted fake runner
- **THEN** the full gate and audit flow runs without invoking Claude Code

### Requirement: OpenSpec status drives stage progress
The system SHALL determine which artifacts exist and which stage is next from OpenSpec's own status output, not from a separately maintained copy.

#### Scenario: Stage derived from status
- **WHEN** the engine needs the next stage for a change
- **THEN** it reads the change's OpenSpec status and chooses the next ready artifact

### Requirement: Local test execution
The system SHALL run the target repository's configured local test command after the apply stage and capture its exit code and output as evidence.

#### Scenario: Tests pass
- **WHEN** the test command exits with code 0
- **THEN** the evidence records success and the output, and the after-tests gate opens

#### Scenario: Tests fail
- **WHEN** the test command exits non-zero
- **THEN** the evidence records the failure and output, and the after-tests gate opens showing the failure

### Requirement: Run can be cancelled
The system SHALL let a client cancel a running agent process and SHALL leave the worktree and trace intact.

#### Scenario: Cancel mid-stage
- **WHEN** a client cancels a running stage
- **THEN** the agent process is stopped, the run is marked cancelled, and events recorded so far remain available
