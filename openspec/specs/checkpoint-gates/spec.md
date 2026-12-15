# checkpoint-gates Specification

## Purpose

Guarantees that an agent-driven change cannot move past a defined decision point until a human has recorded a decision, so every critical step of the work is explicitly approved, answered, or sent back.

## Requirements

### Requirement: Mandatory gates block progress
The system SHALL pause a run at each mandatory gate (proposal, design, tasks, before apply, after tests) and SHALL NOT start the next stage until a human decision for that gate is recorded.

#### Scenario: Run pauses at proposal gate
- **WHEN** the proposal artifact for a change is complete
- **THEN** the run enters a waiting state for the proposal gate and no further agent work starts

#### Scenario: Run proceeds after approval
- **WHEN** a human approves the pending gate
- **THEN** the run moves on to the next stage

#### Scenario: Gates cannot be skipped
- **WHEN** a client asks the engine to start the apply stage while the before-apply gate has no approval
- **THEN** the engine rejects the request and the run stays waiting

### Requirement: Decision types
The system SHALL accept three decision types at a gate: approve, request changes (with a required comment), and answer (for agent-raised questions).

#### Scenario: Request changes needs a comment
- **WHEN** a human submits request-changes with an empty comment
- **THEN** the engine rejects the decision and the gate stays open

#### Scenario: Request changes reruns the stage
- **WHEN** a human submits request-changes with a comment
- **THEN** the agent revises the stage's artifacts using that comment and the same gate opens again

### Requirement: Agent-raised questions
The system SHALL allow the agent to pause a run mid-stage with a question and SHALL resume the same agent session with the human's answer.

#### Scenario: Agent asks a question
- **WHEN** the agent emits a question during a stage
- **THEN** the run enters a waiting state showing the question and any options

#### Scenario: Answer resumes the session
- **WHEN** a human answers the pending question
- **THEN** the agent session continues with the answer and the stage resumes

### Requirement: Gate state survives restart
The system SHALL derive a run's pending gate from recorded state so that restarting the engine does not lose or skip a gate.

#### Scenario: Restart while waiting
- **GIVEN** a run waiting at the tasks gate
- **WHEN** the engine process is restarted
- **THEN** the run is still waiting at the tasks gate and accepts a decision

### Requirement: Decisions are attributed
The system SHALL record who made each decision (user identifier) and when (UTC timestamp).

#### Scenario: Decision carries identity
- **WHEN** a decision is accepted
- **THEN** the stored decision includes the user identifier and a UTC timestamp
