"""Camera-grid state, saved settings, and the loopback control panel."""
import json
import math
import copy
from pathlib import Path
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from grid_keyboard import GridKeyboard, INTERVALS, TONICS


GRID_LIMITS = {'grid_rows': (1, 4), 'grid_cols': (1, 6), 'grid_octave': (1, 4),
               'grid_dwell_ms': (0, 300)}
DEFAULT_GRID_SETTINGS = {'grid_rows': 4, 'grid_cols': 4, 'grid_octave': 3,
                         'grid_dwell_ms': 60, 'grid_hysteresis': .06,
                         'tonic': 'C', 'scale': 'major'}
MAX_SETTINGS_BODY = 16384


def validate_magenta_settings(changes, current=None):
    """Apply a patch containing only supported grid settings."""
    if not isinstance(changes, dict):
        raise ValueError('Settings must be a JSON object.')
    unknown = set(changes) - DEFAULT_GRID_SETTINGS.keys()
    if unknown:
        raise ValueError('Unknown grid setting: ' + ', '.join(sorted(unknown)))
    result = dict(DEFAULT_GRID_SETTINGS if current is None else current)
    for name, value in changes.items():
        if name in GRID_LIMITS:
            low, high = GRID_LIMITS[name]
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f'{name} must be a whole number from {low} to {high}.')
        elif name == 'grid_hysteresis':
            if type(value) not in (int, float) or not 0 <= value <= .25:
                raise ValueError('grid_hysteresis must be between 0 and 0.25.')
        else:
            choices = TONICS if name == 'tonic' else INTERVALS
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f'{name} must be one of {", ".join(choices)}.')
        result[name] = value
    return result


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


class MusicControls:
    def __init__(self, settings_file=None):
        self.lock = threading.Lock()
        self.payload = {'active': False}
        self.settings_file = Path(settings_file) if settings_file is not None else None
        self.magenta = dict(DEFAULT_GRID_SETTINGS)
        self.output_muted = False
        self.transport = {'revision': 0, 'action': 'pause'}
        self.gestures = GridKeyboard()
        self.quit_requested = threading.Event()
        self.tracking_command = None
        self.tracking_status = {'algorithm': 'csrt', 'fps': 0, 'reason': 'Select an object'}
        # Milliseconds stay exact in JavaScript's Number (nanoseconds do not).
        self.settings_revision = time.time_ns() // 1_000_000
        if self.settings_file is not None and self.settings_file.is_file():
            if self.settings_file.stat().st_size > MAX_SETTINGS_BODY:
                raise ValueError('Grid settings file is too large.')
            saved = json.loads(self.settings_file.read_text(encoding='utf-8'),
                               parse_constant=_reject_json_constant)
            if not isinstance(saved, dict):
                raise ValueError('Settings must be a JSON object.')
            # Older Jam settings also stored model controls. Retain its grid settings.
            self.magenta = validate_magenta_settings(
                {key: value for key, value in saved.items() if key in DEFAULT_GRID_SETTINGS})

    def _snapshot_locked(self):
        return {**copy.deepcopy(self.payload), 'magenta': dict(self.magenta),
                'performance_mode': 'grid', 'transport': dict(self.transport),
                'tracking': dict(self.tracking_status), 'output_muted': self.output_muted,
                'settings_revision': self.settings_revision}

    def request_tracking(self, value):
        if not isinstance(value, dict) or value.get('action') not in ('select', 'reset'):
            raise ValueError('Choose select or reset.')
        if value['action'] == 'reset':
            if set(value) != {'action'}:
                raise ValueError('Reset needs only an action.')
            command = {'action': 'reset'}
        else:
            box = value.get('box')
            if set(value) != {'action', 'box'} or not isinstance(box, list) or len(box) != 4:
                raise ValueError('Select needs a normalized [x, y, width, height] box.')
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in box):
                raise ValueError('The selection must contain finite numbers.')
            x, y, w, h = box
            if not (0 <= x <= 1 and 0 <= y <= 1 and .01 <= w <= 1 and .01 <= h <= 1
                    and x+w <= 1.000001 and y+h <= 1.000001):
                raise ValueError('Draw a larger box inside the camera image.')
            command = {'action': 'select', 'box': list(box)}
        with self.lock:
            self.tracking_command = command
        return {'accepted': True}

    def take_tracking_command(self):
        with self.lock:
            command, self.tracking_command = self.tracking_command, None
            return command

    def set_tracking_status(self, algorithm, fps, reason):
        with self.lock:
            self.tracking_status = dict(algorithm=algorithm, fps=round(float(fps), 1), reason=reason)

    def set_transport(self, value):
        if not isinstance(value,dict) or set(value)!={'action'} or value['action'] not in ('play','pause','reset'):
            raise ValueError('Choose play, pause or reset.')
        with self.lock:
            self.transport={'revision':max(self.transport['revision']+1,time.time_ns()//1_000_000),'action':value['action']}
            return dict(self.transport)

    def set_output_muted(self, muted):
        if not isinstance(muted, bool):
            raise ValueError("muted must be true or false.")
        with self.lock:
            self.output_muted = muted
            return {"muted": self.output_muted}

    def toggle_output_muted(self):
        with self.lock:
            self.output_muted = not self.output_muted
            return self.output_muted

    def settings_snapshot(self):
        with self.lock:
            return {"magenta": copy.deepcopy(self.magenta), "settings_revision": self.settings_revision}

    def set_settings(self, changes):
        with self.lock:
            updated = validate_magenta_settings(changes, self.magenta)
            if self.settings_file is not None:
                self.settings_file.parent.mkdir(parents=True, exist_ok=True)
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp",
                            prefix="music_settings_", dir=self.settings_file.parent,
                            delete=False) as output:
                        temporary = Path(output.name)
                        json.dump(updated, output, ensure_ascii=False, indent=2, allow_nan=False)
                        output.write("\n")
                    temporary.replace(self.settings_file)
                finally:
                    if temporary is not None and temporary.exists():
                        temporary.unlink()
            if updated != self.magenta:
                self.magenta = updated
                self.settings_revision = max(self.settings_revision+1, time.time_ns() // 1_000_000)
            return {"magenta": copy.deepcopy(self.magenta), "settings_revision": self.settings_revision}

    def update(self, bbox, shape, now=None):
        with self.lock:
            payload = {'active': bbox is not None, 'updated_at': time.time()}
            if bbox is not None:
                x, y, width, height = bbox
                frame_height, frame_width = shape[:2]
                payload['camera_x'] = (x + width / 2) / frame_width
                payload['camera_y'] = (y + height / 2) / frame_height
            payload.update(self.gestures.update(dict(payload, magenta=self.magenta), now))
            self.payload = payload
            return self._snapshot_locked()

    def snapshot(self):
        with self.lock:
            return self._snapshot_locked()


def start_control_server(controls, port=8765, runtime_provider=None, preview_provider=None):
    def runtime_status():
        if runtime_provider is None:
            return {"mode": "preview", "phase": "ready"}
        try:
            value = runtime_provider()
            if not isinstance(value, dict):
                raise ValueError("Runtime provider must return a JSON object.")
            # Copy while on the HTTP thread; providers cannot alter an in-flight response.
            return json.loads(json.dumps(value, allow_nan=False))
        except Exception:
            return {"mode": "midi", "phase": "error",
                    "error": "MIDI status is unavailable. Check the terminal."}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def _send(self, value, code=200, content_type="application/json; charset=utf-8"):
            body = value if isinstance(value, bytes) else json.dumps(value, allow_nan=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/controls":
                snapshot = controls.snapshot()
                if runtime_provider is not None:
                    snapshot["runtime"] = runtime_status()
                self._send(snapshot)
            elif path == "/runtime":
                self._send(runtime_status())
            elif path == "/settings":
                self._send(controls.settings_snapshot())
            elif path == "/preview.jpg":
                preview = preview_provider() if preview_provider is not None else None
                if preview is None:
                    self._send({"error": "Waiting for the camera."}, 503)
                else:
                    self._send(preview, content_type="image/jpeg")
            elif path in ("/", "/music_panel.html"):
                self._send(Path(__file__).with_name("music_panel.html").read_bytes(),
                           content_type="text/html; charset=utf-8")
            else:
                self._send({"error": "Page not found."}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            if path not in ("/settings", "/playback", "/quit", "/tracking", "/performance"):
                self._send({"error": "Page not found."}, 404)
                return
            origin = self.headers.get("Origin")
            origins = {f"http://127.0.0.1:{self.server.server_port}",
                       f"http://localhost:{self.server.server_port}"}
            if origin is not None and origin not in origins:
                self._send({"error": "Open the panel from the local camera server."}, 403)
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                self._send({"error": "Use application/json for settings."}, 415)
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send({"error": "A valid Content-Length is required."}, 411)
                return
            if not 0 < length <= MAX_SETTINGS_BODY:
                self._send({"error": "Settings body must be between 1 and 16384 bytes."}, 413)
                return
            try:
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError("The settings request was incomplete.")
                value = json.loads(body.decode("utf-8"), parse_constant=_reject_json_constant)
                if path == "/quit":
                    if not isinstance(value, dict) or value:
                        raise ValueError("Quit needs an empty JSON object.")
                    controls.quit_requested.set()
                    self._send({"quit_requested": True})
                elif path == "/performance":
                    self._send(controls.set_transport(value))
                elif path == "/playback":
                    if not isinstance(value, dict) or set(value) != {"muted"}:
                        raise ValueError("Playback needs exactly one boolean muted setting.")
                    self._send(controls.set_output_muted(value["muted"]))
                elif path == "/tracking":
                    self._send(controls.request_tracking(value))
                else:
                    self._send(controls.set_settings(value))
            except (ValueError, UnicodeError) as error:
                self._send({"error": str(error)}, 400)
            except OSError:
                self._send({"error": "Could not save music settings. Check folder permissions."}, 500)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
