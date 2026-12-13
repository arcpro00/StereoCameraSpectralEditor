# Stereo Camera Spectral Editor

Interactive stereo audio editor for low-quality camera recordings of live concerts. The user must be able to select and isolate unwanted audio using time, frequency, and stereo position, remove it, and restore affected instrumental audio with minimal audible artifacts.

The user must be able to preview, store, modify, and render edits without modifying the original audio file.

A selection is temporary until committed as an edit. Each edit stores a time segment, frequency range, stereo range, and removal/restoration parameters.

## Functional Requirements:
- Resume manually stopped playback from the next unwritten frame.
- Import and play stereo audio from a start time to an end time.
- Playback accounts for all previously committed removal and restoration operations.
- Preview the current selection's removal and restoration alongside committed edits.
- Solo the current selection or listen to its inverse.
- Provide two synchronized views: stereo-time and frequency-time (spectrogram).
- Both views contribute to the same selection, sharing a common time range.
- Support rectangular selection of time, frequency, and stereo ranges.
- Default to the full frequency and stereo ranges until narrowed by the user.
- Update selection filters during playback without restarting playback.
- Remove unwanted audio components within a selection.
- Restore instrumental audio affected by the removal operation.
- Store, retrieve, modify, and delete committed edits.
- Apply overlapping edits in a deterministic order.
- Render all committed edits into a new audio output file.

## Non-Functional Requirements:
- Efficient storage of selections, regardless of selection duration or frequency range.
- Store selection boundaries rather than full-resolution masks.
- Avoid reprocessing the entire recording when modifying a localized selection.
- Prevent modification or overwriting of the original audio file.
- Preserve the original sample rate and stereo channels by default.
- Minimize audible artifacts at selection boundaries.
- Ensure preview playback and final rendering use consistent processing logic.
- Keep removal and restoration algorithms modular and independently replaceable.
- Persist committed edits across application restarts.

## Non-goals (nice-to-haves):
- Looped playback.
- Master gain adjustment in the player.
- Freehand and lasso selection.
- Intelligent harmonic selection.
- Automatic audience noise detection.
- Machine learning-based source separation.
- Multi-camera audio processing.

## Capacity:
- Maximum of 5 open audio file sessions at a time on a single computer.
- Each session maintains independent edits, selections, and processed audio caches.
- Only one session requires active playback at a time.
- Expect a maximum of 50 edit references per time bucket under normal usage.
- Edits may span multiple buckets.
- Exceeding 50 edit references per bucket may increase latency but must not cause failure.
- Playback startup latency should be approximately independent of the position within the recording, given comparable edit density and cache availability.
- Playback filter updates may occur as frequently as every 10 ms.
- Target 200 ms for basic removal and restoration previews on small selections.
- More expensive restoration operations may run asynchronously.
- Final rendering does not need to occur in real time.

## API:
These represent logical application interfaces, not necessarily HTTP endpoints.

- Open Session
    - Input: audio file path
    - Output: session ID and audio metadata

- Play
    - Input: session ID, start time, end time, playback mode
    - Playback modes:
        - Original audio
        - Audio with committed edits
        - Solo current selection
        - Inverse current selection
        - Preview current removal and restoration

- Stop
    - Stops active playback and remembers the position in memory.

- Resume
    - Input: session ID
    - Continue the last stopped request with its mode, preview settings and end
      time. Starting another playback or closing that session clears the position.

- Select Region
    - Input: start time, end time, frequency range, stereo range
    - Updates the temporary selection without committing an edit.

- Update Filter
    - Updates the frequency and stereo ranges used during playback.
    - Does not restart playback.

- Preview Edit
    - Input: selection, removal parameters, restoration parameters
    - Processes the selected region without committing an edit.

- Add Edit
    - Commits the current removal and restoration operation.

- Get Edits
    - Retrieves committed edits for a session.

- Update Edit
    - Modifies an existing committed edit.

- Delete Edit
    - Removes a committed edit.

- Render
    - Input: session ID, output file path
    - Applies all committed edits and generates a new audio file.

- Loop (Optional)
    - Input: enabled or disabled
    - Repeats playback between the specified start and end times.
    - Managed by the audio engine rather than repeated play requests.

## Database:

### Audio Sessions:
- Session ID
- Original audio file path
- Sample rate
- Number of channels
- Audio duration
- Created timestamp

### Audio Edits:
- Edit ID
- Session ID
- Start time (seconds)
- End time (seconds)
- Minimum frequency (Hz)
- Maximum frequency (Hz)
- Minimum stereo position (-1 to 1)
- Maximum stereo position (-1 to 1)
- Removal algorithm
- Restoration algorithm
- Algorithm parameters
- Edit application order
- Enabled status
- Created timestamp
- Updated timestamp

## File Storage:
- Original audio files remain unchanged.
- Processed audio segments may be cached separately for each session.
- Rendered audio is stored in a new output file.
- Database stores edit instructions rather than raw audio.
- Temporary selections and playback state are stored in memory.
- Cached audio must be invalidated when dependent edits change.
## Spectral inpainting

- Offer Spectral Inpainting and Temporal Median per edit. New desktop edits
  default to inpainting with removal 1 and restoration 0.5.
- Estimate missing musical components from adjacent audio, preserving stereo
  phase relationships, selection boundaries and unselected components.
  Use one-sided prediction near file edges and median restoration if neither
  side supplies sufficient context. Restoration zero means removal only.
- Preview a selected saved edit by temporarily replacing it in application
  order. Previewing a new edit appends it temporarily. Neither writes edits.
- Back up populated legacy databases before a one-time atomic conversion of
  positive-restoration edits to inpainting. Preserve all other parameters,
  timestamps, IDs, order and enabled state. Persist subsequent method choices,
  including bulk changes to positive-restoration edits in one session.
- Play, preview, commit and update accept a restoration method. Preview
  operations optionally take an edit ID to replace. Expose a session-wide
  method setter. Verify recovery against known clean harmonic mixtures,
  preview/render equivalence and legacy database rollback.

## Playback responsiveness

Prioritize continuous edited playback over instant startup. Target less than
half a second of ordinary startup processing. Allow a longer visible
preparation period for dense edits. Stop must cancel preparation. Resume
continues from the next unwritten frame. Never skip edits or reduce processing
quality to keep up. On starvation, refill and continue in order.

## Adjustable feathering

- Each edit has an independent Feather percentage from 0 to 100. New and
  existing boxes default to zero. Only an explicit Commit or Update saves it.
- Zero retains the existing 3 ms linear time fade and hard spectral mask.
  Positive settings soften removal and restoration inside all three selected
  ranges using Gaussian transitions. At 50% target 20 ms, two frequency bins
  and 0.05 stereo units. At 100% double these widths.
- Limit widths for short and narrow selections to preserve central strength.
  Skip outer frequency and pan limits. Keep both selection outlines fixed
  and indicate the softened edges with shading in each plot.
- Preview, edited playback and export must use the same per-edit weights.
  Solo and inverse retain their existing selection behavior.

## Private macOS distribution

Provide an offline, double-clickable Apple Silicon application and a ZIP for
private testers. Include common camera audio extraction without requiring
a Python, Homebrew or FFmpeg installation. Preserve the per-user session
location. Distribute no recordings, user databases or processed caches.

## Advanced restoration choices

Phase-Refined Inpainting estimates continuous spectral phase from several
resolutions and refines consistency over eight iterations. Harmonic Inpainting
also uses surviving fundamentals to follow related partials. Missing or
unreliable harmonic evidence leaves the phase-refined prediction in place.
Neither method expands a selection. Both honor Remove, Restore and Feather.

Keep Spectral Inpainting as the desktop default. Existing edits retain their
saved method. Allow individual previews, updates, and explicit bulk conversion
through the restoration selector. Precompute advanced repairs at full quality
with cancellable preparation and visible progress. Playback and export share
the same reconstruction. Dense selections can require seconds of preparation.

## Dynamic level matching

Offer Auto Match and Restore Gain for each inpainting edit, independent of
Remove, Restore and Feather. Default new desktop edits to matching on with
zero trim and preserve the original sound of existing boxes. Disable both
controls for Temporal Median. Estimate musical dynamics from nearby clean
audio and surviving partials. Adjust only reconstructed components. Link
channels, taper corrections and warn about output peaks above full scale.
Target less than 1 dB RMS error on controlled predictable gap fixtures.
