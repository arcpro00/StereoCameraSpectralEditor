# Agent Instructions

## Development Guidelines
- Read the system design document in DESIGN.md before implementing changes.
- Implement features incrementally.
- Keep playback, selection, visualization, removal, restoration,
  persistence, and rendering modular.
- Do not implement optional features unless explicitly requested.
- Avoid unrelated changes and unnecessary dependencies.
- Never modify original audio files.

## Testing Requirements
- Use pytest for Python tests.
- Add tests for every new functional component.
- Update existing tests when intended behavior changes.
- Do not modify tests simply to make a failing implementation pass.
- Run the complete test suite before completing a task.

Run:
    uv run pytest -q

- Report failing tests and their causes.
- Do not claim a feature is complete if relevant tests fail.
- Use small, deterministic synthetic stereo audio fixtures.
- Avoid requiring actual concert recordings for automated tests.
- Use temporary directories for database and file storage tests.

## Testing Structure
- tests/unit/: Individual processing components.
- tests/integration/: Interactions between components.
- tests/workflows/: Complete user workflows.

## Public Interfaces
Maintain consistent public interfaces for:
- open_session()
- close_session()
- play()
- stop()
- set_selection()
- update_filter()
- preview_edit()
- commit_edit()
- get_edits()
- update_edit()
- delete_edit()
- render()

Document inputs, outputs, units, and expected behavior.
Do not change public interfaces without updating their callers,
documentation, and tests.

## Required User Workflow Tests

### Workflow 1: Audio Import
- Open a stereo audio file.
- Create a session.
- Verify sample rate, duration, and channel count.
- Verify that the original file remains unchanged.

### Workflow 2: Audio Selection
- Select a time range.
- Narrow the frequency range.
- Narrow the stereo range.
- Generate the selected audio.
- Verify that excluded components are attenuated.
- Verify that the selection has not created a stored edit.

### Workflow 3: Audio Playback
- Play a specified time range.
- Update frequency and stereo filters during playback.
- Verify that filter updates do not reset the playhead.
- Verify original, solo, and inverse playback modes.

### Workflow 4: Removal and Restoration
- Create a selection.
- Preview removal and restoration.
- Verify that audio outside the affected region is unchanged,
  excluding explicitly defined transition boundaries.
- Commit the edit.
- Verify that subsequent edited playback includes the edit.

### Workflow 5: Edit Persistence
- Commit multiple edits.
- Close and reopen the session.
- Verify that edits are preserved.
- Modify and delete edits.
- Verify that dependent caches are invalidated.

### Workflow 6: Rendering
- Commit multiple edits.
- Render the session into a new audio file.
- Verify output duration, sample rate, and channel count.
- Verify consistency between preview and rendered audio.
- Verify that the original file is unchanged.
- Reject attempts to overwrite the original file.

### Workflow 7: Session Isolation
- Open multiple audio sessions.
- Commit an edit to one session.
- Verify that other sessions remain unaffected.
- Enforce the maximum of five open sessions.

## Audio Processing Validation
- Use synthetic sine waves at distinct frequencies.
- Use synthetic stereo signals at distinct stereo positions.
- Use known mixtures of desired audio and unwanted noise.
- Measure attenuation of unwanted components.
- Measure preservation of desired components.
- Verify that processing does not introduce NaN or infinite values.
- Use numerical tolerances for floating-point audio comparisons.

## Completion Criteria
Before completing a task:
1. Run the relevant unit tests.
2. Run integration and workflow tests.
3. Run the complete pytest suite.
4. Review changes for unrelated modifications.
5. Report implementation changes, test results, and limitations.