# Spec Delta

## Purpose

Gives a review client everything a human needs to judge a gate (artifacts, code changes, test evidence, past decisions) through read-only endpoints, without direct access to git or the database.

## ADDED Requirements

### Requirement: Change artifacts are readable
The system SHALL return the content of a run's change artifacts (proposal, specs, design, tasks) with each artifact's id, path and whether it exists yet.

#### Scenario: Artifacts after the proposal stage
- **WHEN** a client requests artifacts for a run whose proposal exists
- **THEN** the response includes the proposal's text and lists design and tasks as not yet existing

#### Scenario: Multiple spec files
- **WHEN** a change has several capability specs
- **THEN** each spec file is returned as its own entry with its capability path

### Requirement: Code diff of a run
The system SHALL return the unified diff of a run's branch against the commit it was created from, with a per-file summary.

#### Scenario: Diff after apply
- **WHEN** the agent has changed files in the run's worktree and the changes are committed
- **THEN** the diff lists those files with added and removed line counts and the unified diff text

#### Scenario: No changes yet
- **WHEN** a run has made no commits
- **THEN** the diff is empty and the file summary is empty

### Requirement: Test evidence is readable
The system SHALL return a run's test evidence entries with command, exit code, a pass/fail flag, timestamp and output, newest last.

#### Scenario: Failing tests shown
- **WHEN** the latest evidence has a non-zero exit code
- **THEN** it is returned with passed set to false and the stored output

### Requirement: Decision history is complete
The system SHALL return a run's decisions oldest first, each with gate, type, comment, user, time, and the evidence it references, if any.

#### Scenario: History order
- **WHEN** a gate was decided twice (request changes, then approve)
- **THEN** both decisions are returned in the order they were made

### Requirement: Review endpoints never change state
The system SHALL NOT modify runs, decisions, artifacts or git state in response to any review API request.

#### Scenario: Repeated reads
- **WHEN** a client calls the review endpoints repeatedly
- **THEN** run state, decisions and branch HEAD are unchanged

### Requirement: Unknown runs are reported
The system SHALL answer review requests for an unknown run with a not-found error.

#### Scenario: Unknown run id
- **WHEN** a client requests artifacts for a run id that does not exist
- **THEN** the system responds with 404
