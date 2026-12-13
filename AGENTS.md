# Agent Instructions

## Project Documentation
- Read DESIGN.md and ARCHITECTURE.md before implementing changes.
- DESIGN.md defines functional requirements, non-functional
  requirements, capacity, public interfaces, and user workflows.
- ARCHITECTURE.md defines the technology stack, data structures,
  storage strategy, processing pipeline, and architectural decisions.
- Follow the requirements and constraints in both documents.
- Do not silently introduce conflicting architectural decisions.
- If the documents conflict, identify the conflict before implementing
  the affected functionality.

## Development Guidelines
- Implement features incrementally.
- Keep playback, selection, visualization, removal, restoration,
  persistence, and rendering modular.
- Separate UI logic from audio processing and persistence logic.
- Follow the technology stack specified in ARCHITECTURE.md.
- Follow the data structures and storage strategies specified
  in ARCHITECTURE.md.
- Do not introduce new major dependencies or replace existing
  technologies without justification and approval.
- Do not prematurely optimize data structures without evidence
  of a performance bottleneck.
- Do not implement optional features unless explicitly requested.
- Avoid unrelated changes and unnecessary dependencies.
- Never modify original audio files.

## Architecture Guidelines
- Maintain clear interfaces between application components.
- Keep audio processing independent of the UI framework.
- Keep expensive processing off the main UI thread.
- Do not perform database queries, filesystem operations, or
  expensive computations inside real-time audio callbacks.
- Maintain a single source of truth for committed edits.
- Treat processed audio caches as derived, replaceable data.
- Ensure preview playback and final rendering use consistent
  processing logic.
- Document significant architectural changes in ARCHITECTURE.md
  after approval.
- Update DESIGN.md when approved functional requirements change.

## Testing Requirements
- Use pytest for Python tests.
- Use pytest-qt for desktop UI and interaction tests.
- Add tests for every new functional component.
- Update existing tests when intended behavior changes.
- Do not modify tests simply to make a failing implementation pass.
- Run the complete test suite before completing a task.
- Use small, deterministic synthetic stereo audio fixtures.
- Avoid requiring actual concert recordings for automated tests.
- Avoid requiring physical audio output devices for automated tests.
- Use temporary directories for database and file storage tests.
- Mock hardware-dependent interfaces where necessary, but test
  actual signal processing implementations.

Run from the repository root:

    uv run pytest -q
    uv run ruff check .
    uv run ruff format --check .

- Report failing tests and their causes.
- Report tests that could not be executed and explain why.
- Do not claim a feature is complete if relevant tests fail.

## Testing Structure
- tests/unit/: Individual processing components.
- tests/integration/: Interactions between components.
- tests/workflows/: Complete user workflows.
- tests/ui/: Desktop UI and interaction tests.
- tests/fixtures/: Shared synthetic audio and test data.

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

- Follow interface requirements defined in DESIGN.md.
- Document inputs, outputs, units, side effects, and expected behavior.
- Validate inputs at public interface boundaries.
- Do not change public interfaces without updating their callers,
  documentation, and tests.
- Internal helper functions and implementation details may change
  as long as public behavior remains consistent.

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
- Verify that both visualization views reflect the same selection.

### Workflow 3: Audio Playback
- Play a specified time range.
- Update frequency and stereo filters during playback.
- Verify that filter updates do not reset the playhead.
- Verify original, edited, solo, and inverse playback modes.
- Verify that playback respects the specified time boundaries.

### Workflow 4: Removal and Restoration
- Create a selection.
- Preview removal and restoration.
- Verify that audio outside the affected region is unchanged,
  excluding explicitly defined transition boundaries.
- Verify that previewing does not create a committed edit.
- Commit the edit.
- Verify that subsequent edited playback includes the edit.

### Workflow 5: Edit Persistence
- Commit multiple edits.
- Close and reopen the session.
- Verify that edits are preserved.
- Modify and delete edits.
- Verify that dependent caches are invalidated.
- Verify that overlapping edits are applied in deterministic order.

### Workflow 6: Rendering
- Commit multiple edits.
- Render the session into a new audio file.
- Verify output duration, sample rate, and channel count.
- Verify consistency between preview and rendered audio under
  equivalent processing settings.
- Verify that the original file is unchanged.
- Reject attempts to overwrite the original file.

### Workflow 7: Session Isolation
- Open multiple audio sessions.
- Commit an edit to one session.
- Verify that other sessions remain unaffected.
- Enforce the maximum of five open sessions.
- Verify that closing a session releases its runtime resources
  without deleting committed edits.

## Data Structure Validation
- Test data structures and invariants defined in ARCHITECTURE.md.
- Verify conversion between time and audio sample indices.
- Verify half-open time interval boundaries.
- Test edit overlap queries for:
    - Non-overlapping intervals.
    - Partially overlapping intervals.
    - Fully contained intervals.
    - Identical intervals.
    - Adjacent intervals.
    - Empty edit collections.
- Verify deterministic edit ordering.
- Verify that database records and in-memory edit state remain
  consistent after edits are added, modified, or deleted.
- Verify that invalid time, frequency, and stereo ranges are rejected.
- Verify cache invalidation after dependent edits change.

## Audio Processing Validation
- Use synthetic sine waves at distinct frequencies.
- Use synthetic stereo signals at distinct stereo positions.
- Use known mixtures of desired audio and unwanted noise.
- Measure attenuation of unwanted components.
- Measure preservation of desired components.
- Verify that processing does not introduce NaN or infinite values.
- Verify that processing preserves audio duration and channel count.
- Verify that full-range selection preserves the original signal
  within numerical tolerance.
- Verify that solo and inverse selections reconstruct the original
  signal when combined under equivalent masking settings.
- Use numerical tolerances for floating-point audio comparisons.
- Do not assume that passing numerical tests guarantees perceptually
  transparent restoration.

## Performance Validation
- Follow performance targets defined in DESIGN.md.
- Benchmark performance-sensitive operations independently.
- Measure selection updates, edit overlap queries, restoration
  processing, and audio buffer preparation.
- Use representative audio durations and selection sizes.
- Do not introduce strict timing assertions into ordinary unit tests
  when results depend on hardware performance.
- Do not claim performance targets have been met without measurements.
- Identify bottlenecks before introducing architectural optimizations.

## Completion Criteria
Before completing a task:
1. Verify that the implementation follows DESIGN.md.
2. Verify that the implementation follows ARCHITECTURE.md.
3. Run the relevant unit tests.
4. Run integration, workflow, and relevant UI tests.
5. Run the complete pytest suite.
6. Run linting and formatting checks.
7. Review changes for unrelated modifications.
8. Update documentation where necessary.
9. Report implementation changes, test results, architectural
   decisions, and known limitations.