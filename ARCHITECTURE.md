## Technology Stack:

### Desktop Interface:
- PySide6 for the desktop application and UI.
- PyQtGraph for interactive spectrograms, stereo-time
  visualizations, selection, zooming, and playback cursors.
- Qt signals and slots for event-driven interactions.

### Audio Processing:
- NumPy for audio representation and numerical operations.
- SciPy for STFT, inverse STFT, masking, and filtering.
- librosa for additional spectral and harmonic analysis.
- SoundDevice for buffered real-time audio playback.
- SoundFile for audio reading and writing.
- FFmpeg for extracting audio from camera recordings.

### Persistence:
- SQLite for session and edit persistence.
- Python sqlite3 for database access.
- Local filesystem for original audio, caches, and renders.

### Development and Testing:
- uv for dependency management.
- pytest for unit and integration testing.
- pytest-qt for desktop UI and interaction testing.
- Ruff for linting and formatting.
- Matplotlib for experimental analysis only.

### Architectural Constraints:
- Run entirely on the local computer.
- No web server or HTTP API required.
- Use Python interfaces between application components.
- Keep audio processing off the main UI thread.
- Use buffered audio playback.
- Separate UI logic from signal processing logic.

## Database and Storage Decisions:

### Session and Edit Storage:
- Use SQLite relational tables with a one-to-many
  relationship between audio sessions and audio edits.
- Use primary keys for session and edit identification.
- Use foreign keys to associate edits with sessions.
- Store algorithm parameters as JSON.
- Store algorithm versions for reproducibility.
- Treat SQLite as the source of truth for committed edits.

### Time Interval Representation:
- Store edit boundaries as integer audio sample frame indices.
- Use half-open intervals [start_sample, end_sample).
- Convert to seconds for display in the UI.
- Index database edits by session ID and start sample.

### Runtime Edit Index:
- Use a direct-indexed bucket array per audio session.
- Divide the audio timeline into fixed-size chunks.
- Each bucket contains a set of IDs of edits overlapping
  that chunk.
- Store edit objects separately in a dictionary indexed
  by edit ID.
- Calculate bucket indices directly from sample indices:
    - First bucket = start_sample // chunk_size
    - Last bucket = (end_sample - 1) // chunk_size
- Retrieve candidate edits from all buckets overlapping
  the requested playback interval.
- Deduplicate edit IDs when querying multiple buckets.
- Check exact interval boundaries to exclude false matches.
- Apply enabled overlapping edits according to integer
  edit_order.
- Update affected buckets when edits are added, modified,
  or deleted.
- Reconstruct the bucket array from SQLite when opening
  an audio session.
- Encapsulate interval queries behind an EditStore interface.
- Do not perform database queries during real-time playback.

### Cache Structure:
- Cache processed audio in fixed-size chunks.
- Use the same chunk boundaries as the runtime edit index.
- Use a dictionary indexed by session ID and chunk index.
- Store cache version information.
- Invalidate chunks affected by added, modified, or deleted
  edits.
- When modifying an edit, invalidate chunks overlapping
  both its previous and updated intervals.
- Account for processing context and overlapping edit
  dependencies during cache invalidation.
- Use LRU eviction to bound in-memory cache usage.
- Treat cached audio as replaceable derived data.
- Allow independent retrieval and processing of any chunk
  without processing preceding chunks.

### Temporary State:
- Store current selections as dataclasses.
- Store playback state in memory.
- Use a dictionary mapping session IDs to active sessions.
- Do not persist temporary selections as committed edits.

### Performance Considerations:
- Single bucket access: O(1).
- Edit lookup by ID: O(1) average.
- Interval query: O(b + c) average before application-order
  sorting, where b is the number of buckets visited and
  c is the number of candidate edit references examined.
- Edit insertion and deletion: O(b) average, where b is
  the number of buckets occupied by the edit.
- Memory complexity: O(n + B + R), where n is the number
  of edits, B is the total number of buckets, and R is
  the total number of stored edit references.
- Playback startup performance should be approximately
  independent of the position within the recording,
  given comparable edit density and cache availability.
- Keep chunk size configurable and determine an appropriate
  default through benchmarking.
## Restoration processing and compatibility

SQLite restoration/version pairs identify temporal median (1) or inpainting
(2). Database user_version 1 marks the one-time conversion. Use SQLite
online backup to a timestamped sibling before upgrading populated databases.
Commit the row changes and marker together. Reject unknown algorithm pairs.

For inpainting, read 2048 frames on each available side aligned outward to
the 256-frame hop grid. Apply only earlier edits to these windows. Estimate
per-channel median bin magnitudes and stereo-shared phase increments from
complete STFT frames. Propagate boundary phases to absolute frame positions
and crossfade the complex predictions with a smoothstep curve. Subtract
removal times the masked difference between original and restoration-scaled
prediction through the existing inverse STFT and time fades. Use the sole
available prediction or fall back to median if both windows are unavailable.

Memoize boundary estimates by edit within each chunk computation. Propagate
invalidation across the full output of later inpainting edits when their
context changes. Bulk changes clear the session cache. Temporary replacements
bypass committed chunk caches and retain the original application order.

## Buffered playback

A producer reads and processes audio while a separate worker feeds blocking
PortAudio writes in 256-frame blocks. The bounded queue holds about ten seconds
for edited/original playback and half a second for interactive modes (minimum
two chunks). Start after roughly 500 ms of prepared audio, 100 ms for interactive
modes, or the remaining interval if shorter. Slow initial processing raises
the watermark to capacity. Edited/original request 50 ms of device buffering.
Selection changes in interactive modes and committed edit revisions discard
obsolete queued data. Stop and resume track submitted frames. The UI estimates
audible position using reported device latency.

For edited playback, scan requested buckets before playback. At 48 kHz prepare
buckets with nine or more references plus immediate neighbors into a temporary
file before playback. Lower the threshold at higher rates. Close the file
on cancellation, failure or completion. Dense short edits share a forward
pass bounded to 16 chunks and 131072 frames. Crop transforms on the hop grid
with context. Cache up to 256 committed inpainting boundary estimates per
session, clearing them on edits. Preview keeps isolated estimates.

After 350 ms without another edit, a cancellable worker warms up to 64
affected chunks, prioritizing stopped and selected positions. Playback
preempts warmup. All derived data is disposable.

## Per-edit feathering

Store a normalized feather number in the edit's JSON parameters. A missing
key means zero. No database migration or change to restoration versions is
required. Carry the value through temporary preview edits and resume state.
Use existing edit invalidation for changes. Never store a full mask.

For positive feather f, multiply the binary STFT mask by inward frequency
and pan weights before inverse STFT. Apply the time weight to the resulting
delta in absolute sample coordinates. For normalized inward distance u
clamped to [0, 1], use (exp(-4.5 (1-u)^2) - exp(-4.5)) / (1-exp(-4.5)).
Widths are max(3, 40f) ms, 4f STFT bins and 0.1f pan units per edge,
limited to half the range with discrete rounding to preserve a central
sample and bin. Bands containing at most two bins keep both at full
frequency weight. Skip fades at DC, Nyquist and the hard left/right limits.
Zero bypasses Gaussian calculations and uses the original processing path.

## macOS packaging

The optional uv packaging group supplies PyInstaller for a windowed arm64
bundle. Development resolves FFmpeg through PATH. Frozen builds resolve
a checksum-pinned source build of the audio extraction helper relative to
the PyInstaller runtime directory. FFmpeg is a separate process with file
input and network protocols disabled. The archive contains its sources,
build flags and third-party notices. Ad-hoc signing, signature verification,
Mach-O dependency inspection and an isolated offscreen smoke test run locally.
No changes to the database schema or application storage paths are required.

## Advanced inpainting

The existing method registry adds phase refined (3) and harmonic (4).
No schema migration is required. Analysis reads earlier edits in order over
twice the selection duration on each side, clipped to 200 ms through two
seconds and the available recording. Use Hann windows of 512, 1024, 2048,
4096 and 8192 frames with 75% overlap where enough samples exist. Use one
side when necessary and the temporal median path without usable boundaries.

Measure instantaneous frequencies from wrapped inter-frame phase deviations
shared across channels. Integrate between boundary estimates, distribute
the residual phase using smoothstep, and lock nearby bins to dominant peaks.
For harmonic mode, score candidate roots against integer partials, follow
surviving local ridges outside the selected band and use their phase and
envelope to adjust confident partial groups. Weight the synthesized signals
by stability, spectral centroid, onset flux and cross-resolution agreement.
Project eight times between waveform and the 1024-point editing grid,
retaining reliable coefficients, target magnitudes and interchannel phase.
Apply edit strengths and inward feathering once.

Compute 32768-frame tiles with 8192 frames of overlap context on each side,
using absolute phase references. Cache up to 48 analysis or tile entries per
session. Spill evicted committed tiles to a local temporary file. Clear this
cache on edits and close the file on invalidation or session close. Extend
dependent chunk invalidation to cover analysis and tile context. Precompute
affected playback chunks into the temporary playback file before streaming.

## Inpainting level adjustment

The edit parameters JSON adds auto_match and restore_gain_db. Missing keys
mean false and 0 dB. No schema migration is needed. Cache gain-adjusted
tiles and their boundary references in the existing repair cache. Include
matched spectral edits in dependency invalidation and playback preparation.

Use the median of stereo-averaged frame powers over up to 200 ms per edge.
Interpolate RMS references over the gap and modulate stable partials with
surviving harmonic envelopes. Compare predicted and reference power inside
the selection across overlapping half-octave bands. Ignore negligible power
and halve confidence for one-sided context. Smooth neighboring band gains
and use 25 ms attack and 150 ms release coefficients over 24 prior hops
inside each padded tile. Clamp automatic correction to ±9 dB and total
correction including manual trim to ±12 dB. Apply the same multipliers to
both channels before restoration strength and mask blending. Median fallback
without viable reconstruction boundaries receives no compensation.
