# StereoCameraSpectralEditor
Interactive stereo audio restoration tool for live concert camera recordings, using spatial-spectral editing to isolate and remove unwanted audience noise while preserving instrumental audio

## Run locally

Install uv, Python 3.13 or newer, and FFmpeg on PATH for camera containers.
Run `uv run stereocameraspectraleditor` from the repository root. Playback
requires a PortAudio-compatible output device supporting the recording rate.

Open a stereo recording. Drag in either plot to set time and its vertical
range. The other plot keeps its vertical range and follows the new times.
Scroll to zoom. Reset selection restores the full recording and both ranges.
Choose a playback mode and use Play range or Play all. Dragging during
solo, inverse or preview updates the filter within the original playback
interval. Stop ends playback.

Set Remove and Restore between 0 and 1. Preview mode auditions both controls
on top of saved edits. Commit adds a new edit. To revise one, choose it
from the edit list, adjust the rectangle or strengths and click Update.
Delete removes the chosen edit. Render WAV writes all saved edits to a
new 32-bit floating-point stereo WAV at the source sample rate.

The desktop database lives at `~/.stereo-camera/sessions.sqlite`. Reopen
the same original path to recover edits. Keep the source in place and
unchanged. Files replaced with the same length and rate cannot be distinguished.
Camera audio is decoded into a temporary directory until session close.

## Python API

Import `Editor` and `Selection` from `stereocameraspectraleditor`.
Use `Editor(database_path, chunk_size=8192)` on one owning thread and
call `close()` when finished. Chunk sizes are in frames, in multiples
of 256. The desktop app runs storage and processing jobs on a worker.
Selection changes can also be made from the UI during playback.

- `open_session(path)` returns `(sid, metadata)` with rate in Hz, frames,
  channels and duration in seconds. Up to five distinct files can be open.
  `close_session(sid)` releases the file and runtime state, preserving edits.
- `set_selection(sid, start, end, frequency=None, stereo=(-1, 1))`
  takes seconds rounded to nearest frames, an optional Hz pair up to
  Nyquist and a pan pair from −1 (left) to +1 (right). It returns a
  temporary `Selection(start, end, frequency, stereo)` whose times are
  integer frames, start inclusive and end exclusive.
  `update_filter(sid, frequency, stereo)` replaces both ranges, keeps
  times and returns the new selection.
- `play(sid, start, end, mode="edited", removal=1, restoration=0)`
  starts asynchronous playback in seconds, replacing any active stream.
  Modes are `original`, `edited`, `solo`, `inverse` and `preview`.
  Solo and inverse split the edited signal. Preview uses the extra
  strengths. `stop()` waits for playback to stop. Inspect `player.error`
  for asynchronous errors and `player.position` for frames written.
- `preview_edit(sid, selection=None, removal=1, restoration=0)` returns
  the selected interval as a float32 array shaped (frames, 2), without
  storing an edit. It allocates the entire result. Use playback for
  streaming. `commit_edit` takes the same arguments and returns the saved
  edit. Both default to the current selection.
- `get_edits(sid)` returns edits in application order.
  `update_edit(sid, i, selection=None, removal=None, restoration=None, enabled=None)`
  returns the revised edit, preserving omitted values and order.
  `delete_edit(sid, i)` removes edit ID i. Changes invalidate dependent chunks.
- `render(sid, path)` streams enabled edits in commit order to a new WAV.
  Existing paths raise FileExistsError. Invalid ranges raise ValueError
  and unknown session or edit IDs raise KeyError.

## Processing and verification

The stereo mask uses relative channel magnitudes per STFT bin. A 1024-frame
Hann window advances by 256 frames. Removal fades over 3 ms inside each
edge. Restoration retains a fraction of the local nine-frame median
magnitude with the original phase. It targets brief transients over steady
tones. It can retain sustained noise and cannot recover instruments hidden
completely by other sounds. The plots sample up to 1000 source windows,
so short events can be missed on long recordings. Zoom enlarges that overview.
Dense overlapping edits increase processing cost and can interrupt playback.

Run `uv run pytest -q`, `uv run ruff check .` and
`uv run ruff format --check .`. Set `QT_QPA_PLATFORM=offscreen` for
headless tests. Run `uv run python benchmarks/audio.py` to compare chunk
sizes on a synthetic one-minute 48 kHz recording. Timings exclude device
latency and UI drawing.
