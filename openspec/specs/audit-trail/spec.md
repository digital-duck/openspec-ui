# audit-trail Specification

## Purpose

Produces a trustworthy, reviewable record of who decided what and what the agent did, with git as the source of truth and the database as an index that can be rebuilt.

## Requirements

### Requirement: Decisions are committed to git
The system SHALL write every decision, with its gate, type, comment, user identifier and UTC timestamp, to a file in the change's directory and commit it on the run's branch.

#### Scenario: Approval leaves a file
- **WHEN** a human approves a gate
- **THEN** a decision record exists in the change directory and is committed on the run branch

#### Scenario: History is append-only
- **WHEN** a gate is decided more than once, such as request-changes followed by approve
- **THEN** earlier decision records remain and later ones are added

### Requirement: Database is an index, not the authority
The system SHALL store runs, decisions, events and feedback in the database, and SHALL be able to rebuild the decision history from the committed files if the database is lost.

#### Scenario: Database rebuilt
- **GIVEN** committed decision files for a change and an empty database
- **WHEN** a reindex is run
- **THEN** the decisions for that change are restored in the database

#### Scenario: Conflict resolution
- **WHEN** the database and the committed files disagree about a decision
- **THEN** the committed files are treated as correct and the discrepancy is reported

### Requirement: Run trace
The system SHALL persist agent events (messages, tool calls, file edits, test output) in order, linked to the run, the stage, and the commit SHA current at that time.

#### Scenario: Trace is ordered and linked
- **WHEN** a client reads the trace of a finished stage
- **THEN** events appear in the order they happened, each with its stage and commit SHA

### Requirement: Honest trace scope
The system SHALL NOT present captured traces as the agent's internal reasoning, and SHALL label them as agent messages and actions.

#### Scenario: Trace labelling
- **WHEN** a trace is returned or exported
- **THEN** it identifies its content as messages and actions, with no field implying hidden reasoning

### Requirement: Portable storage layer
The system SHALL access persistent state only through a repository interface and SHALL NOT depend on database-engine-specific behavior, so the storage backend can be replaced by configuration.

#### Scenario: Backend chosen by configuration
- **WHEN** the database URL setting changes to another supported engine
- **THEN** the engine works without code changes beyond running migrations

#### Scenario: Records carry ownership
- **WHEN** any run or decision is stored
- **THEN** it includes a user identifier and a workspace identifier

### Requirement: Evidence is recorded with decisions
The system SHALL link test evidence for the after-tests gate to the decision made on it.

#### Scenario: Approval references evidence
- **WHEN** a human approves the after-tests gate
- **THEN** the decision record references the test run's exit code and a stored copy of its output
