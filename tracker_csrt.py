"""Select an object in a webcam frame and follow it with OpenCV CSRT."""

import argparse
import math
import sys
import time
import threading
from pathlib import Path
import webbrowser
from camera_display import draw_display
from grid_keyboard import draw_grid
from music_controls import MusicControls, start_control_server
from object_trackers import SyntheticCamera


WINDOW = 'Blob Grid | Magenta RT2'


def new_tracker():
    import cv2 as cv
    if hasattr(cv, 'TrackerCSRT_create'):
        params = cv.TrackerCSRT_Params()
        params.template_size = 160
        return cv.TrackerCSRT_create(params)
    legacy = getattr(cv, 'legacy', None)
    if legacy is not None and hasattr(legacy, 'TrackerCSRT_create'):
        return legacy.TrackerCSRT_create()
    raise RuntimeError('CSRT requires opencv-contrib-python. Install requirements.txt.')


class LatestCamera:
    """Continuously drain camera buffers; retain only the newest frame."""

    def __init__(self, capture):
        self.capture = capture
        self.condition = threading.Condition()
        self.stopped = threading.Event()
        self.frame = None
        self.sequence = 0
        self.failed = False
        self.timestamp = 0.0
        self.delivered_time = 0.0
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        while not self.stopped.is_set():
            ok, frame = self.capture.read()
            with self.condition:
                if not ok:
                    self.failed = True
                    self.condition.notify_all()
                    return
                self.frame = frame
                self.timestamp = time.monotonic()
                self.sequence += 1
                self.condition.notify_all()

    def read(self, previous_sequence):
        with self.condition:
            ready = self.condition.wait_for(
                lambda: self.sequence != previous_sequence or self.failed, timeout=3)
            if not ready or self.failed:
                raise RuntimeError("Camera stopped returning frames.")
            self.delivered_time = self.timestamp
            return self.sequence, self.frame

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=1)


def predicted_contour(state, bbox):
    """Move the last segmentation with the current tracker box."""
    import numpy as np
    if "contour" not in state:
        return None
    x, y, w, h = bbox
    px, py, pw, ph = state["bbox"]
    points = state["contour"].astype(np.float64).copy()
    points[:, :, 0] = (points[:, :, 0] - px) * w / pw + x
    points[:, :, 1] = (points[:, :, 1] - py) * h / ph + y
    return np.rint(points).astype(np.int32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--contour-every", type=int, default=4,
                        help="Segment every N tracking frames (default: 4)")
    parser.add_argument("--show-box", action="store_true",
                        help="Also display the CSRT bounding box")
    parser.add_argument("--hide-box", action="store_true",
                        help="Hide the diagnostic box when a contour is available")
    parser.add_argument("--controls-port", type=int, default=8765,
                        help="Local music-control HTTP port; 0 disables the server")
    parser.add_argument('--midi-port',default=None,help='MIDI destination name, or virtual to create Blob Grid')
    parser.add_argument('--start-playing',action='store_true',help='Start the grid transport without pressing Play')
    parser.add_argument('--demo',action='store_true',help='Use an animated test target instead of the webcam')
    parser.add_argument('--headless',action='store_true',help='Hide video UI for automated demo runs')
    parser.add_argument('--duration',type=float,default=0,help='Stop after N seconds; zero runs until quit')
    parser.add_argument('--open-controls',action='store_true',help='Open the grid control panel in your browser')
    parser.add_argument('--settings-file',type=Path,default=Path(__file__).resolve().parent / 'tmp/jam-grid-settings.json',
                        help='Local file for saved editable music settings')
    args = parser.parse_args()
    if args.contour_every < 1:
        parser.error("--contour-every must be positive")
    if not 0 <= args.controls_port <= 65535:
        parser.error("--controls-port must be between 0 and 65535")
    if args.duration<0:
        parser.error('--duration must be nonnegative')
    if args.headless and not args.demo:
        parser.error('--headless requires --demo')
    try:
        import cv2 as cv
    except ImportError:
        raise RuntimeError("Install dependencies: python -m pip install -r requirements.txt")
    cv.setNumThreads(2)

    new_tracker()
    cap = None if args.demo else cv.VideoCapture(args.camera)
    tracker = None
    segmentation = {}
    fps = 0.0
    previous = time.perf_counter()
    camera = None
    preview = None
    sequence = 0
    tracking_frames = 0
    outline_ok = False
    uncertain_since = None
    idle_status = "Press S to select an object"
    controls = MusicControls(settings_file=args.settings_file)
    if args.start_playing:
        controls.set_transport({'action':'play'})
    control_server = None
    midi=None
    started=time.monotonic()
    try:
        if args.midi_port:
            from midi_output import MidiOutput
            midi=MidiOutput(controls.snapshot,args.midi_port)
        if cap is not None and not cap.isOpened():
            raise RuntimeError(f"Cannot open camera {args.camera}. Try --camera 1.")
        if cap is not None:
            cap.set(cv.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv.CAP_PROP_FPS, 30)
            cap.set(cv.CAP_PROP_BUFFERSIZE, 1)
        if args.controls_port:
            from camera_preview import CameraPreview
            preview = CameraPreview()
            control_server = start_control_server(controls, args.controls_port,runtime_provider=midi.snapshot if midi else None,
                                                  preview_provider=preview.snapshot)
            print(f"Editable music controls: http://127.0.0.1:{args.controls_port}/")
            if args.open_controls and not args.headless:
                webbrowser.open(f'http://127.0.0.1:{args.controls_port}/')
        camera = SyntheticCamera() if args.demo else LatestCamera(cap)
        if not args.headless:
            cv.namedWindow(WINDOW, cv.WINDOW_NORMAL)
        print('S select | R clear | P panel | Space mute | Q quit')
        while True:
            if controls.quit_requested.is_set():
                break
            sequence, frame = camera.read(sequence)
            if args.duration and time.monotonic()-started>=args.duration:
                break
            command = controls.take_tracking_command()
            if command is not None:
                controls.update(None, frame.shape)
                tracker = None
                segmentation.clear()
                outline_ok = False
                uncertain_since = None
                if command['action'] == 'select':
                    height, width = frame.shape[:2]
                    nx, ny, nw, nh = command['box']
                    left, top = int(nx*width), int(ny*height)
                    bbox = (left, top, min(width-left, max(3, int(nw*width))),
                            min(height-top, max(3, int(nh*height))))
                    replacement = new_tracker()
                    replacement.init(frame, bbox)
                    tracker = replacement
                    outline_ok = segment_object(frame, bbox, segmentation) is not None
                    segmentation['updated'] = time.perf_counter()
                    tracking_frames = 0
                idle_status = 'Press S to select an object'
            if args.demo and tracker is None:
                tracker=new_tracker()
                tracker.init(frame,camera.bbox)
                segmentation.clear()
            display = frame.copy()
            status = idle_status
            color = (0, 220, 255)
            control_box = None
            if tracker is not None:
                located, bbox = tracker.update(frame)
                valid = bool(located)
                if valid and all(math.isfinite(float(v)) for v in bbox):
                    x, y, w, h = map(int, bbox)
                    height, width = frame.shape[:2]
                    left, top = max(0, x), max(0, y)
                    right, bottom = min(width - 1, x + w), min(height - 1, y + h)
                    if right > left and bottom > top:
                        uncertain_since = None
                        color = (50, 230, 50)
                        current_box = (left, top, right - left, bottom - top)
                        control_box = current_box
                        tracking_frames += 1
                        refresh = tracking_frames % args.contour_every == 0
                        if refresh or "contour" not in segmentation:
                            contour = segment_object(frame, current_box, segmentation)
                            outline_ok = contour is not None
                            segmentation["updated"] = time.perf_counter()
                        elif outline_ok and time.perf_counter() - segmentation.get("updated", 0) < 0.3:
                            contour = predicted_contour(segmentation, current_box)
                        else:
                            contour = None
                        if contour is not None:
                            cv.drawContours(display, [contour], -1, color, 2,
                                            cv.LINE_AA)
                        if args.show_box or not args.hide_box or contour is None:
                            cv.rectangle(display, (left, top), (right, bottom),
                                         (0, 220, 255), 1)
                        status = 'CSRT tracking'
                        center=(left+(right-left)/2,top+(bottom-top)/2)
                        cv.circle(display,tuple(map(int,center)),4,(255,220,50),-1)
                        if contour is None:
                            status += " | Outline unavailable"
                    else:
                        valid = False
                else:
                    valid = False
                if not valid:
                    # Retry tracking briefly while releasing the current note.
                    if uncertain_since is None:
                        uncertain_since = time.perf_counter()
                    outline_ok = False
                    status = 'Target uncertain | hold still or press S'
                    if time.perf_counter() - uncertain_since > 0.6:
                        tracker = None
                        segmentation.clear()
                        idle_status = "Target lost | press S to select again"
                        status = idle_status
                    color = (0, 80, 255)
            now = time.perf_counter()
            musical = controls.update(control_box, frame.shape)
            elapsed = now - previous
            previous = now
            if elapsed > 0:
                current_fps = 1 / elapsed
                fps = current_fps if fps == 0 else 0.9 * fps + 0.1 * current_fps
            controls.set_tracking_status('csrt', fps, status)
            draw_grid(display, musical.get('grid'))
            if preview is not None:
                preview.publish(display)
            if not args.headless:
                display = draw_display(display, musical)
                cv.imshow(WINDOW, display)
            key = (cv.waitKey(1) & 0xFF) if not args.headless else 255
            if key in (ord("q"), ord("Q"), 27):
                break
            if not args.headless and cv.getWindowProperty(WINDOW, cv.WND_PROP_VISIBLE) < 1:
                break
            if key==ord('p') and control_server is not None:
                webbrowser.open(f'http://127.0.0.1:{args.controls_port}/')
            if key==32:
                controls.toggle_output_muted()
            if key in (ord("r"), ord("R")):
                controls.update(None, frame.shape)
                tracker = None
                segmentation.clear()
                outline_ok = False
                uncertain_since = None
                idle_status = "Press S to select an object"
            elif key in (ord("s"), ord("S")):
                controls.update(None, frame.shape)
                selection_window = "Select object | Enter: confirm | Esc: cancel"
                bbox = cv.selectROI(selection_window, frame, showCrosshair=True,
                                    fromCenter=False)
                cv.destroyWindow(selection_window)
                if bbox[2] > 1 and bbox[3] > 1:
                    replacement = new_tracker()
                    replacement.init(frame, tuple(map(int, bbox)))
                    tracker = replacement
                    segmentation.clear()
                    outline_ok = segment_object(frame, bbox, segmentation) is not None
                    segmentation["updated"] = time.perf_counter()
                    tracking_frames = 0
                    uncertain_since = None
                    idle_status = "Press S to select an object"
                previous = time.perf_counter()
                fps = 0.0
    finally:
        if midi is not None:
            midi.close()
        if preview is not None:
            preview.close()
        controls.update(None, (480, 640))
        if control_server is not None:
            control_server.shutdown()
            control_server.server_close()
        if camera is not None:
            camera.close()
        if cap is not None:
            cap.release()
        cv.destroyAllWindows()


def segment_object(frame, bbox, state=None):
    """Estimate a foreground contour in a padded, downscaled tracking region.

    GrabCut learns foreground/background appearance without a target-color rule.
    Warp the previous accepted contour with the tracking box, seed GrabCut with
    that shape, and reject foreground components inconsistent with that target.
    """
    import cv2 as cv
    import numpy as np

    x, y, w, h = map(int, bbox)
    height, width = frame.shape[:2]
    if w < 3 or h < 3:
        return None
    padding = max(8, int(max(w, h) * 0.15))
    x0, y0 = max(0, x - padding), max(0, y - padding)
    x1, y1 = min(width, x + w + padding), min(height, y + h + padding)
    if x1 <= x0 or y1 <= y0:
        return None
    crop = frame[y0:y1, x0:x1]
    scale = min(1.0, 160 / max(crop.shape[:2]))
    small = cv.resize(crop, (max(3, round(crop.shape[1] * scale)),
                             max(3, round(crop.shape[0] * scale))))
    sh, sw = small.shape[:2]
    sx, sy = sw / crop.shape[1], sh / crop.shape[0]
    left = max(1, min(sw - 2, round((x - x0) * sx)))
    top = max(1, min(sh - 2, round((y - y0) * sy)))
    right = max(left + 1, min(sw - 1, round((x + w - x0) * sx)))
    bottom = max(top + 1, min(sh - 1, round((y + h - y0) * sy)))
    mask = np.zeros((sh, sw), np.uint8)
    prior = None
    if state and "contour" in state:
        px, py, pw, ph = state["bbox"]
        points = state["contour"].astype(np.float64).copy()
        points[:, :, 0] = ((points[:, :, 0] - px) * w / pw + x - x0) * sx
        points[:, :, 1] = ((points[:, :, 1] - py) * h / ph + y - y0) * sy
        prior = np.zeros_like(mask)
        cv.drawContours(prior, [np.rint(points).astype(np.int32)], -1, 255, -1)
        prior[:top] = 0
        prior[bottom:] = 0
        prior[:, :left] = 0
        prior[:, right:] = 0
        if np.count_nonzero(prior) < 20:
            return None
        # Probable labels allow the boundary to change without forcing stale pixels.
        mask[top:bottom, left:right] = cv.GC_PR_BGD
        band = cv.dilate(prior, np.ones((9, 9), np.uint8))
        mask[(band > 0) & (mask != cv.GC_BGD)] = cv.GC_PR_FGD
    mode = cv.GC_INIT_WITH_MASK if prior is not None else cv.GC_INIT_WITH_RECT
    try:
        cv.grabCut(small, mask, (left, top, right - left, bottom - top),
                   np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64),
                   1 if prior is not None else 2, mode)
    except cv.error:
        return None
    foreground = np.where((mask == cv.GC_FGD) | (mask == cv.GC_PR_FGD),
                          255, 0).astype(np.uint8)
    # Closing connects small gaps without erasing thin structures such as fingers.
    foreground = cv.morphologyEx(foreground, cv.MORPH_CLOSE,
                                np.ones((3, 3), np.uint8))
    contours, _ = cv.findContours(foreground, cv.RETR_EXTERNAL,
                                  cv.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    candidates = [c for c in contours if cv.contourArea(c) >= 20]
    if not candidates:
        return None
    if prior is not None:
        prior_area = np.count_nonzero(prior)
        matches = []
        for candidate in candidates:
            component = np.zeros_like(prior)
            cv.drawContours(component, [candidate], -1, 255, -1)
            area = np.count_nonzero(component)
            intersection = np.count_nonzero((component > 0) & (prior > 0))
            overlap = intersection / max(1, area + prior_area - intersection)
            if overlap >= 0.2 and 0.35 <= area / prior_area <= 2.5:
                matches.append((overlap, candidate))
        if not matches:
            # Retain the last accepted seed, but never display a stale contour.
            return None
        contour = max(matches, key=lambda match: match[0])[1]
    else:
        # Selection-box center identifies the target more reliably than blob size.
        center = ((left + right) / 2, (top + bottom) / 2)
        contour = min(candidates, key=lambda c:
                      max(0, -cv.pointPolygonTest(c, center, True)))
    if cv.contourArea(contour) < 20:
        return None
    contour = contour.astype(np.float64)
    contour[:, :, 0] = contour[:, :, 0] / sx + x0
    contour[:, :, 1] = contour[:, :, 1] / sy + y0
    contour = np.rint(contour).astype(np.int32)
    if state is not None:
        state["contour"] = contour.copy()
        state["bbox"] = (x, y, w, h)
    return contour


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
