# Blob Grid

Blob Grid turns a webcam into a MIDI keyboard. Draw a box around an object and move it across the camera image. Each grid cell plays a note in MRT2 Jam, which generates the audio locally on your Mac.

**[Watch the demo](media/blob-grid-demo.mp4)** (30 sec, MP4)

## Run on macOS

Use an Apple Silicon Mac, a webcam, and Python 3.12. Install **MRT2 Jam** from the [official Magenta RealTime 2 download](https://magenta.withgoogle.com/mrt2). Open Jam once and finish setting up a model before playing.

From the repository folder, run:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash magenta-midi.sh
```

The launcher opens Jam, connects to `MRT2 - Jam Input`, and starts the camera and [local control panel](http://127.0.0.1:8765/). Allow camera access when macOS prompts.

1. In the panel, click **Select object** and drag a tight box around a well-lit target. You can also press **S** in the native camera window.
2. Move the target across the labeled cells. Keep it in one cell to hold that note.
3. Use **Clear**, **Pause notes**, or **Mute notes** to release the held note. Use `bash magenta-midi.sh --stop` to close both the controller and Jam.

| Default grid | Left to right |
| --- | --- |
| Top row | A4 · B4 · C5 · D5 · E5 |
| Bottom row | C4 · D4 · E4 · F4 · G4 |

The panel can save changes to the grid dimensions, starting octave, key, scale, and tracking response. Jam controls its sound, style, and audio output.

## Check the setup

| Task | Command |
| --- | --- |
| Send two test notes without the camera | `bash magenta-midi.sh --test-notes` |
| Select another webcam | `bash magenta-midi.sh --camera 1` |
| List available MIDI destinations | `.venv/bin/python midi_output.py --list` |
| Use a named MIDI destination | `bash magenta-midi.sh --midi-port "Port name"` |

Close the controller before running the test notes. Jam should show D4, then A4, and release them. Check Jam’s playback and output settings if its keys move and you hear silence. To use a virtual output, run `bash magenta-midi.sh --midi-port virtual` and choose **Blob Grid** as the MIDI input in Jam.

See the [technical report](PROJECT.md) for the tracking and MIDI implementation, verification commands, and limitations.
