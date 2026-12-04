"""One authoritative camera-grid mapping for labels, note events and MIDI.

Coordinates are raw normalized image coordinates (no compass remapping).
Notes ascend left to right, then from the bottom row towards the top.
"""
import math
import time

INTERVALS = {'major':(0,2,4,5,7,9,11),'minor':(0,2,3,5,7,8,10),
    'dorian':(0,2,3,5,7,9,10),'mixolydian':(0,2,4,5,7,9,10),'pentatonic':(0,2,4,7,9)}

TONICS = {'C':0,'C#':1,'D':2,'Eb':3,'E':4,'F':5,'F#':6,
          'G':7,'Ab':8,'A':9,'Bb':10,'B':11}
NAMES = ('C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B')


def grid_layout(settings):
    rows, cols = settings.get('grid_rows',4), settings.get('grid_cols',4)
    intervals = INTERVALS[settings.get('scale','major')]
    base = 12*(settings.get('grid_octave',3)+1)+TONICS[settings.get('tonic','C')]
    cells = []
    for row in range(rows):
        for col in range(cols):
            degree = (rows-1-row)*cols+col
            pitch = base+12*(degree//len(intervals))+intervals[degree%len(intervals)]
            # Settings validation bounds all supported combinations to MIDI range.
            cells.append(dict(index=row*cols+col,row=row,col=col,pitch=pitch,
                              label=NAMES[pitch%12]+str(pitch//12-1)))
    return dict(rows=rows,cols=cols,cells=cells)


class GridKeyboard:
    """Dwell + spatial hysteresis. Release immediately on lost tracking.

    Frame updates may stop during selection: consumers must also expire stale
    controls. An event changes only on note-on/off, never on a held frame.
    """
    def __init__(self):
        self.layout = None
        self.signature = None
        self.active = None
        self.candidate = None
        self.since = 0.
        self.event = 0

    def _release(self):
        if self.active is not None:
            self.event += 1
        self.active = self.candidate = None

    def update(self, controls, now=None):
        now = time.monotonic() if now is None else now
        settings = controls.get('magenta',{})
        signature = tuple(settings.get(k,d) for k,d in
            [('grid_rows',4),('grid_cols',4),('grid_octave',3),('tonic','C'),('scale','major')])
        if signature != self.signature:
            self._release()
            self.signature = signature
            self.layout = grid_layout(settings)
        x, y = controls.get('camera_x'), controls.get('camera_y')
        valid = controls.get('active') and all(isinstance(v,(float,int)) and math.isfinite(v)
                                               and 0<=v<=1 for v in (x,y))
        if not valid:
            self._release()
            return self.snapshot()
        rows, cols = self.layout['rows'], self.layout['cols']
        candidate = min(rows-1,int(y*rows))*cols+min(cols-1,int(x*cols))
        if self.active is not None and candidate != self.active:
            cell = self.layout['cells'][self.active]
            margin = settings.get('grid_hysteresis',.06)
            if ((cell['col']-margin)/cols <= x <= (cell['col']+1+margin)/cols and
                (cell['row']-margin)/rows <= y <= (cell['row']+1+margin)/rows):
                candidate = self.active
        if candidate != self.candidate:
            self.candidate, self.since = candidate, now
        if candidate != self.active and now-self.since >= settings.get('grid_dwell_ms',60)/1000-1e-9:
            self.active = candidate
            self.event += 1
        return self.snapshot()

    def snapshot(self):
        cell = self.layout['cells'][self.active] if self.active is not None else None
        return dict(note_event=self.event,note_pitches=[cell['pitch']] if cell else [],
                    performance=dict(pitch=cell['pitch'],label=cell['label']) if cell else None,
                    grid=dict(self.layout or {},active_cell=self.active,candidate_cell=self.candidate))


def draw_grid(frame, grid):
    """Draw exactly the layout used by the note mapper on the camera pixels."""
    import cv2 as cv
    if not grid or not grid.get('cells'):
        return frame
    height,width = frame.shape[:2]
    for cell in grid['cells']:
        x0=round(cell['col']*width/grid['cols']);x1=round((cell['col']+1)*width/grid['cols'])
        y0=round(cell['row']*height/grid['rows']);y1=round((cell['row']+1)*height/grid['rows'])
        active=cell['index']==grid['active_cell']
        if active:
            roi=frame[y0:y1,x0:x1];tint=roi.copy();tint[:]=(160,210,55)
            cv.addWeighted(tint,.35,roi,.65,0,dst=roi)
        color=(195,245,105) if active else (210,215,220)
        cv.rectangle(frame,(x0,y0),(x1-1,y1-1),color,2 if active else 1)
        scale=min(.55,max(.3,width/grid['cols']/190))
        label=cell['label']
        cv.putText(frame,label,(x0+7,y0+24),cv.FONT_HERSHEY_SIMPLEX,scale,(15,20,25),4,cv.LINE_AA)
        cv.putText(frame,label,(x0+7,y0+24),cv.FONT_HERSHEY_SIMPLEX,scale,color,1,cv.LINE_AA)
    return frame
