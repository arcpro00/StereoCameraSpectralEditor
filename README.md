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
interval. Stop saves your place. Click Resume to continue with the same mode,
preview settings and end time, using the current selection. Play range or
Play all starts fresh and replaces the saved position.

New desktop edits start with Spectral Inpainting, Remove 1 and Restore 0.5.
Remove controls attenuation and Restore mixes reconstructed audio into the
removed portion. Both range from 0 to 1. Preview auditions a new edit after
saved edits. With a saved edit selected, Preview temporarily replaces it in
order. Choose Update to save that change or New edit to preview an addition. Commit adds a new edit. To revise one, choose it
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
  strengths. `stop()` waits for playback to stop. Use `can_resume(sid)`
  to check availability. `resume(sid)` restarts at the next unwritten frame
  or raises ValueError if unavailable. Inspect `player.error`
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
edge. Temporal Median retains a fraction of the local nine-frame median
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


## Inpainting and existing recordings

On first launch with existing sessions the editor backs up the database as
`~/.stereo-camera/sessions.sqlite.<timestamp>.bak` and switches saved edits
with Restore above zero to Spectral Inpainting. Disabled edits stay disabled.
To revert, select Temporal Median and click **Apply method to all restorations**
for the current recording. This immediately saves the choice for every edit
with positive Restore, including disabled ones. Alternatively select one edit,
choose a method, preview, and click Update. Re-export to hear changes in a WAV.

Inpainting predicts sustained frequency components from audio just outside
the selection. Place the time edges in clean audio. Long gaps, changing pitch
and noisy boundaries can produce fading or incorrect tones. If neither side
has a full context window, processing uses Temporal Median.

Python callers can pass `restoration_method="inpainting"` or
`"temporal median"` to play, preview_edit, commit_edit and update_edit.
Omitting it preserves the existing method on update and defaults to median
for other calls. Preview playback and preview_edit accept `replace_id` for
temporary replacement. `set_restoration_method(sid, restoration_method)`
persists the session-wide conversion. Edit records expose restoration_method
and version.

## Buffered playback

Play and Resume may show **Preparing audio…** while the editor works ahead.
Heavily edited regions anywhere in the requested range can extend this wait
and use temporary disk space. Play range limits the work to a shorter interval
and its dependencies. Stop also cancels preparation. If audio runs out the
player pauses to refill without skipping frames.

Run `uv run python benchmarks/playback.py` for a paced synthetic output test
with separate and overlapping edits. The player exposes startup seconds,
peak_frames (queue depth rounded to chunks), refills and device underruns.
The simulation measures processing, Python allocations and scheduling against
the requested output latency. It cannot measure physical device performance.

## Feather one edit

Choose a saved box from the edit list, adjust **Feather**, choose **Preview**
and click **Play range**. Click **Update** to save that box. Use **Commit**
for a new box. Existing and new edits start at 0%. Return to 0% to restore
the original edge behavior. No other boxes are changed.

Feather gradually reduces the repair toward the inside edges of the box.
The shading in each plot approximates the transition. At 50% the transition
extends up to 20 ms, two frequency bins and 0.05 stereo units on each side.
At 100% these widths double. Narrow boxes use shorter transitions. The
center retains full strength. Try less feathering if noise remains audible
near an edge. Solo and inverse continue to audition the selection itself.

Python callers can pass the keyword `feather` from 0.0 to 1.0 to `play`
(for Preview), `preview_edit`, `commit_edit` and `update_edit`.
The default is zero except that updates preserve an omitted value.
`get_edits` returns each saved value as `Edit.feather`.
Run `uv run python benchmarks/playback.py --feather` for simulated playback
with 50% feathering.

## Apple Silicon private testing build

Unzip the macOS archive, drag **Stereo Camera Spectral Editor.app** to
Applications and open it in Finder. Use Open inside the app to select media.
The app includes Python, Qt, the audio libraries and an offline FFmpeg helper
for common camera containers including MP4, MOV and MKV. It extracts the
first audio track and requires stereo. Unsupported codecs can fail to import.
The app uses the same per-user database and original paths as the development
version. Close the development version before editing the same sessions.

This build is ad-hoc signed for private testing and has no Developer ID
notarization. macOS may block a downloaded copy. See
[Apple's guidance on downloaded apps](https://support.apple.com/en-us/102445).
Share the entire ZIP with its Notices folder. Keep the checksum separately.
To check the archive from its directory, run
`shasum -a 256 -c Stereo-Camera-Spectral-Editor-0.1.0-macOS-arm64.zip.sha256`.

### Rebuild

On an Apple Silicon Mac with Xcode Command Line Tools, uv and Python 3.13,
run from the repository root:

```sh
uv run --group packaging python scripts/build_macos.py
```

The first build downloads the pinned FFmpeg source and verifies SHA-256,
then compiles the helper locally. Subsequent builds reuse it under build/.
Start with an empty build directory when changing the FFmpeg configuration.
PyInstaller builds a windowed app, and the build script verifies the archive
by extracting it and running an offscreen test with simulated audio output.
Generated app, ZIP and SHA-256 files in dist/ are replaced on rebuild.
Tested on macOS 14.7.8 arm64. No Intel build is included.

## Choosing an advanced repair

Select an edit, choose a restoration method and use **Preview** before
clicking **Update**. Keep Restore above zero to hear reconstruction.
Spectral Inpainting remains the default. Old boxes keep their methods.

- **Phase-Refined Inpainting** blends multiple window sizes and aligns
  predictions from both sides. Try it where a repair sounds hollow.
- **Harmonic Inpainting** also follows surviving pitches. For a sustained
  note or vibrato, select the damaged partials while leaving the fundamental
  outside the frequency box. Place time boundaries in clean audio.

Both methods use full quality during preview. Stop cancels preparation.
The percentage tracks the requested chunks scanned, not remaining time.
A long repair or overlapping edits may take several seconds. On changing
chords, strong percussion, or a missing fundamental the simpler methods
may sound better. Harmonic matching is local and cannot isolate every
instrument or recover notes absent from all available context.

For the Python API use `restoration_method="phase refined"` or
`restoration_method="harmonic"`. Run `uv run python benchmarks/restoration.py`
to compare mean squared error and preview milliseconds on synthetic tones.
Use `uv run python benchmarks/playback.py --harmonic` for paced playback.
Older builds cannot load edits using versions 3 and 4.

## Matching the volume of a repair

Select a box, choose an inpainting method, and preview with **Restore at 1**
and **Auto Match** checked. Auto Match estimates musical levels from nearby
audio. If a dip remains, try **Restore Gain** at +1 or +2 dB. Click Update
to save that box. A peak warning means the output exceeded digital full
scale. Reduce gain and audition again. Export does not automatically limit peaks.

New desktop edits start with Auto Match enabled and 0 dB trim. Existing
boxes keep their previous sound until you change them. Temporal Median
does not use either control. Matching adjusts only the predicted signal.
Restore still scales that signal, so 0.5 applies about −6 dB. With Auto Match
off, +6 dB approximately doubles the prediction. Automatic correction is
limited to ±9 dB and the combined adjustment to ±12 dB. Gain cannot replace
missing notes or correct destructive cancellation everywhere.

Python callers can pass auto_match (bool) and restore_gain_db (−12 to +12)
to play in preview mode, preview_edit, commit_edit and update_edit. For
compatibility omitted values default to False and 0 dB in the API. Updates
retain omitted settings. Reopen saved projects with this build because older
builds may not recognize the additional JSON fields. Use
`uv run python benchmarks/playback.py --match` for simulated playback.
