"""Latest-frame browser preview; JPEG encoding never blocks OpenCV tracking."""
import threading
import time


class CameraPreview:
    def __init__(self, fps=12):
        self.interval = 1 / fps
        self.next_frame = 0.0
        self.condition = threading.Condition()
        self.frame = None
        self.jpeg = None
        self.stopped = False
        self.thread = threading.Thread(target=self._encode, name='Camera preview', daemon=True)
        self.thread.start()

    def publish(self, frame):
        now = time.monotonic()
        if now < self.next_frame:
            return
        self.next_frame = now + self.interval
        # Own the copy: OpenCV may draw on/reuse the source after this call.
        frame = frame.copy()
        with self.condition:
            self.frame = frame
            self.condition.notify()

    def _encode(self):
        import cv2 as cv
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.frame is not None or self.stopped)
                if self.stopped:
                    return
                frame, self.frame = self.frame, None
            ok, encoded = cv.imencode('.jpg', frame, [cv.IMWRITE_JPEG_QUALITY, 78])
            if ok:
                with self.condition:
                    self.jpeg = encoded.tobytes()

    def snapshot(self):
        with self.condition:
            return self.jpeg

    def close(self):
        with self.condition:
            self.stopped = True
            self.frame = None
            self.condition.notify()
        self.thread.join(timeout=2)
