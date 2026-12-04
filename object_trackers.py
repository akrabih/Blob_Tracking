"""Synthetic camera used to verify the CSRT grid without hardware."""
import math
import cv2 as cv
import numpy as np


class SyntheticCamera:
    """Repeatable textured red target with a non-target distractor."""
    def __init__(self):
        import time
        self.started=time.monotonic()
        self.next_frame=self.started
        self.sequence=0
        self.bbox=None

    def read(self, previous_sequence):
        import time
        delay=self.next_frame-time.monotonic()
        if delay>0:
            time.sleep(delay)
        self.next_frame=time.monotonic()+1/30
        t=time.monotonic()-self.started
        self.delivered_time=time.monotonic()
        frame=np.full((480,640,3),(42,34,28),np.uint8)
        x=int(320+200*math.sin(t*.9))
        y=int(245+120*math.sin(t*1.3))
        cv.rectangle(frame,(70,170),(115,310),(80,180,70),-1)
        cv.circle(frame,(x,y),30,(30,30,225),-1)
        cv.circle(frame,(x-8,y-8),8,(80,80,250),-1)
        cv.line(frame,(x-20,y+6),(x+18,y+6),(10,10,140),3)
        self.bbox=(x-32,y-32,64,64)
        self.sequence+=1
        return self.sequence,frame

    def close(self):
        pass
