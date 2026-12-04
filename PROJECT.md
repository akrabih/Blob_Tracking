# Blob Grid technical report

Blob Grid uses a selected object as a handheld musical controller. The project implements the webcam interaction, grid mapping, and MIDI note lifecycle. MRT2 Jam receives standard MIDI and generates the sound locally. [Magenta RealTime 2](https://magenta.github.io/magenta-realtime/)

## Signal path

```mermaid
flowchart LR
    A[Webcam] --> B[OpenCV CSRT tracker]
    B --> C[Bounding-box center]
    C --> D[Grid cell and MIDI pitch]
    D --> E[Local MIDI output]
    E --> F[MRT2 Jam audio]
    B --> G[Tracking overlay]
    D --> G
```

| Stage | Implementation |
| --- | --- |
| Capture and selection | A capture worker keeps the latest frame, with a requested 640 × 480 at 30 FPS. The player selects a rectangle in the browser preview or native camera window. [Tracker](tracker_csrt.py) |
| Object tracking | OpenCV CSRT follows the selected rectangle. GrabCut periodically updates the visible outline. The normalized center of the clipped tracking rectangle determines the note, so an unsuccessful outline refresh leaves pitch mapping to the tracker. [Tracker](tracker_csrt.py) |
| Grid mapping | Each normalized position selects a row and column. Pitch ascends left to right from the bottom row. A new cell must hold for 60 ms by default, and a margin of 6% of the cell size reduces switching near boundaries. The same layout drives the drawn labels and outgoing pitches. [Grid mapper](grid_keyboard.py) |
| MIDI output | A worker checks control snapshots every 10 ms. It releases the previous note before sending the next note-on, uses MIDI channel 1 and velocity 90, and expires snapshots after 500 ms. Pause, mute, tracking loss, and shutdown release held notes. [MIDI adapter](midi_output.py) |
| Browser controls | The server binds to loopback and exposes the preview, grid settings, selection commands, and outgoing-note status. Settings persist locally in `tmp/jam-grid-settings.json`. [Control server](music_controls.py) · [Browser panel](music_panel.html) |

The browser reports which messages the controller sent. Jam’s visible keys and audible output are the way to check what the receiver did. Jam can keep playing its own accompaniment after the controller releases a note.

## Verification

```sh
.venv/bin/python -m unittest discover -v
.venv/bin/python app.py --demo --headless --duration 5 --controls-port 0 --settings-file tmp/grid-check.json
```

The tests cover the default pitch map, dwell and hysteresis, repeated-note suppression, note-off ordering, port setup, and browser preview and selection handoff. The synthetic run uses real CSRT on a generated moving target.

On macOS, run `.venv/bin/python tools/verify_jam_midi.py` to test CSRT output through a CoreMIDI loopback receiver. The optional `--browser` flag requires Playwright and Chromium. To test the full setup, run `bash magenta-midi.sh --test-notes`, then move a physical target across the grid and compare the camera labels with Jam’s highlighted keys and audio.

## Limits

CSRT follows a single selection. It can drift or lose the target during occlusion, and reselection is manual. The grid plays one note at a time at fixed velocity. End-to-end camera-to-audio latency has not been measured.

## Components

The controller uses [OpenCV](https://github.com/opencv/opencv), [NumPy](https://github.com/numpy/numpy), [Mido](https://github.com/mido/mido), and [python-rtmidi](https://github.com/SpotlightKid/python-rtmidi). The [MRT2 Jam application and model](https://magenta.withgoogle.com/mrt2) are installed separately.

The demo’s source baseline was `0e5b778` on `codex/grid-keyboard`.
