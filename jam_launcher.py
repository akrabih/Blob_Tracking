"""Open MRT2 Jam and connect the camera grid to its MIDI destination."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
JAM_PORT = 'MRT2 - Jam Input'


def wait_for_jam(mido, timeout=20):
    deadline = time.monotonic() + timeout
    while True:
        if JAM_PORT in mido.get_output_names():
            return JAM_PORT
        if time.monotonic() >= deadline:
            raise RuntimeError('Jam did not create its MIDI input. Open MRT2 - Jam and try again.')
        time.sleep(.2)


def existing_tracker(port):
    """Avoid opening the webcam twice when the launcher is run again."""
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.5):
            pass
    except OSError:
        return None
    try:
        with urlopen(f'http://127.0.0.1:{port}/controls', timeout=2) as response:
            state = json.load(response)
        if not isinstance(state, dict):
            raise ValueError('Not a tracker response')
    except (OSError, ValueError, URLError) as error:
        raise RuntimeError(f'Port {port} is in use. Close the previous launcher or use --controls-port 8766.') from error
    return state


def initialize_settings(path):
    """Initialize the demo layout once, preserving existing edits."""
    if not path.exists():
        from music_controls import MusicControls
        controls = MusicControls(settings_file=path)
        controls.set_settings(dict(grid_rows=2, grid_cols=5, grid_octave=4,
                                   tonic='C', scale='major'))


def test_notes(port_name):
    """Send D4 then A4 through the same note-on/off adapter as the camera."""
    import mido
    from midi_output import MidiNotes
    with mido.open_output(port_name) as port:
        notes = MidiNotes(port.send, mido.Message)
        try:
            for event, pitch in enumerate((62, 69), 1):
                print(f'Jam test: {"D4" if pitch == 62 else "A4"} (MIDI {pitch})', flush=True)
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    notes.update(dict(active=True, note_pitches=[pitch], note_event=event,
                                      transport={'action': 'play'}, updated_at=time.time()))
                    time.sleep(.05)
        finally:
            notes.release()
    print('D4 → A4 → release sent. Check the highlighted keys and sound in Jam.', flush=True)


def stop_jam(port):
    """Release this controller's notes and quit Jam so its accompaniment stops."""
    try:
        state=existing_tracker(port) if port else None
    except RuntimeError:
        state=None
    if state is not None and (state.get('runtime') or {}).get('mode')=='midi':
        for path,value in [('/performance',{'action':'pause'}),('/quit',{})]:
            request=Request(f'http://127.0.0.1:{port}{path}',data=json.dumps(value).encode(),
                            headers={'Content-Type':'application/json'},method='POST')
            try:
                with urlopen(request,timeout=2) as response:
                    response.read()
            except OSError:
                pass  # A stopped tracker must not prevent quitting the sound app.
    if sys.platform=='darwin':
        subprocess.run(['osascript','-e',
            'if application id "com.google.mrt2.jam" is running then tell application id "com.google.mrt2.jam" to quit'],check=True)
    print('MIDI controller stopped and MRT2 Jam closed.',flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--midi-port', default='auto', help='auto connects directly to Jam; virtual creates Blob Grid')
    parser.add_argument('--controls-port', type=int, default=8765)
    parser.add_argument('--settings-file', type=Path, default=ROOT/'tmp/jam-grid-settings.json')
    parser.add_argument('--test-notes', action='store_true', help='Send D4 then A4 to Jam, release both and exit')
    parser.add_argument('--stop', action='store_true', help='Release controller notes and close MRT2 Jam to stop all its sound')
    args, extra = parser.parse_known_args(argv)
    if not 0 <= args.controls_port <= 65535:
        parser.error('--controls-port must be between 0 and 65535')
    forbidden={'--audio','--bridge','--bridge-url','--bridge-config','--runtime-status-file'}
    if any(argument.split('=',1)[0] in forbidden for argument in extra):
        parser.error('This launcher only sends MIDI notes to MRT2 Jam. Audio and model bridge options are unavailable here.')
    if args.stop:
        stop_jam(args.controls_port)
        return 0
    try:
        import cv2  # Check dependencies before opening Jam or the webcam.
        import mido
        import rtmidi
    except ImportError as error:
        raise RuntimeError('Install dependencies: .venv/bin/python -m pip install -r requirements.txt') from error
    mido.set_backend('mido.backends.rtmidi')
    port_name = args.midi_port
    state = existing_tracker(args.controls_port) if args.controls_port else None
    if state is not None:
        runtime = state.get('runtime') or {}
        if (not args.test_notes and runtime.get('mode') == 'midi' and not runtime.get('error')
                and runtime.get('midi_port') == (JAM_PORT if port_name == 'auto' else 'Blob Grid' if port_name == 'virtual' else port_name)):
            if sys.platform == 'darwin' and port_name == 'auto':
                subprocess.run(['open', '-a', 'MRT2 - Jam'], check=True)
            webbrowser.open(f'http://127.0.0.1:{args.controls_port}/')
            print('The MIDI camera is already running. Use Select object and Play in its controls.', flush=True)
            return 0
        raise RuntimeError('A tracker is already running. Close its camera with Q before starting this route.')
    if port_name == 'auto':
        if sys.platform != 'darwin':
            raise RuntimeError('Automatic MRT2 Jam launch requires macOS. Use --midi-port with a destination name instead.')
        print('Opening MRT2 Jam…', flush=True)
        subprocess.run(['open', '-a', 'MRT2 - Jam'], check=True)
        port_name = wait_for_jam(mido)
    if port_name != 'virtual' and port_name not in mido.get_output_names():
        raise RuntimeError(f'MIDI destination {port_name!r} is unavailable. Open Jam before connecting.')
    if args.test_notes:
        if port_name == 'virtual':
            raise RuntimeError('--test-notes requires the direct Jam destination.')
        test_notes(port_name)
        return 0
    initialize_settings(args.settings_file)
    print(f'MIDI → {port_name}. Select your object; entering a region presses its key in Jam.', flush=True)
    print('MRT2 Jam makes all sound. This controller sends piano key presses only.', flush=True)
    print('Q closes the camera. To stop Jam and its sound: bash magenta-midi.sh --stop', flush=True)
    command = [sys.executable, '-u', str(ROOT/'app.py'),
               '--midi-port', port_name, '--start-playing', '--open-controls',
               '--controls-port', str(args.controls_port), '--settings-file', str(args.settings_file), *extra]
    os.execv(sys.executable, command)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f'Jam grid: {error}', file=sys.stderr)
        raise SystemExit(1)
