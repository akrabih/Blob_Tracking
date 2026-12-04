"""Browser selection hands off to the camera thread without changing music."""
import json
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import cv2 as cv
import numpy as np

from camera_preview import CameraPreview
from music_controls import MusicControls, start_control_server


class TrackingInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.controls = MusicControls()
        self.preview = CameraPreview()
        self.server = start_control_server(self.controls, 0, preview_provider=self.preview.snapshot)
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.preview.close()

    def post(self, value, origin=None):
        headers = {'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        return urlopen(Request(self.base+'/tracking', data=json.dumps(value).encode(), headers=headers), timeout=3)

    def test_browser_selection_is_taken_once_and_preserves_the_music(self):
        self.controls.set_settings({'grid_rows': 2, 'grid_cols': 5})
        before = self.controls.settings_snapshot()
        command = {'action': 'select', 'box': [.2, .3, .25, .4]}
        with self.post(command) as response:
            self.assertTrue(json.load(response)['accepted'])
        self.assertEqual(self.controls.take_tracking_command(), command)
        self.assertIsNone(self.controls.take_tracking_command())
        self.assertEqual(self.controls.settings_snapshot(), before)
        with self.post({'action': 'reset'}):
            self.assertEqual(self.controls.take_tracking_command(), {'action': 'reset'})

    def test_invalid_and_cross_origin_selections_never_reach_the_camera(self):
        for command in ({}, [], {'action': 'unknown'}, {'action': 'reset', 'box': [0,0,1,1]},
                        {'action': 'select', 'box': [0,0,0,0]},
                        {'action': 'select', 'box': [.9,0,.2,.2]},
                        {'action': 'select', 'box': [True,0,.2,.2]},
                        {'action': 'select', 'box': [0,0,.2]}):
            with self.subTest(command=command), self.assertRaises(HTTPError) as error:
                self.post(command)
            self.assertEqual(error.exception.code, 400)
        with self.assertRaises(HTTPError) as error:
            self.post({'action': 'reset'}, origin='https://another.example')
        self.assertEqual(error.exception.code, 403)
        self.assertIsNone(self.controls.take_tracking_command())

    def test_preview_is_an_actual_frame_and_does_not_wait_on_the_tracker(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base+'/preview.jpg')
        self.assertEqual(error.exception.code, 503)
        frame = np.zeros((120,160,3), np.uint8)
        frame[:,:,2] = 210
        self.preview.publish(frame)
        frame[:] = 0  # Publisher and encoder do not share mutable pixels.
        deadline = time.monotonic()+2
        while self.preview.snapshot() is None and time.monotonic()<deadline:
            time.sleep(.01)
        with urlopen(self.base+'/preview.jpg') as response:
            self.assertEqual(response.headers['Content-Type'], 'image/jpeg')
            decoded = cv.imdecode(np.frombuffer(response.read(), np.uint8), cv.IMREAD_COLOR)
        self.assertEqual(decoded.shape, (120,160,3))
        self.assertGreater(decoded[:,:,2].mean(), 200)
        self.assertLess(decoded[:,:,:2].mean(), 5)


if __name__ == '__main__':
    unittest.main()
