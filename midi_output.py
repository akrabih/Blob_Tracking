"""Optional standard MIDI route to MRT2 Jam; no model or private API required."""
import argparse
from collections import deque
import threading
import time


class MidiNotes:
    """Note transitions shared by the real port and deterministic tests."""
    def __init__(self, send, message):
        self.send, self.message = send, message
        self.active = set()
        self.event = None

    def update(self, controls, now=None):
        now = time.time() if now is None else now
        fresh = 0 <= now-controls.get('updated_at',0) < .5
        enabled = (fresh and controls.get('active') and not controls.get('output_muted')
                   and controls.get('transport',{}).get('action')=='play')
        notes = set(controls.get('note_pitches',[])) if enabled else set()
        notes = {p for p in notes if isinstance(p,int) and 0<=p<=127}
        event=controls.get('note_event')
        retrigger=bool(notes and event != self.event)
        for pitch in sorted(self.active if retrigger else self.active-notes):
            self.send(self.message('note_off',note=pitch,velocity=0,channel=0))
        for pitch in sorted(notes if retrigger else notes-self.active):
            self.send(self.message('note_on',note=pitch,velocity=90,channel=0))
        self.active, self.event = notes, event

    def release(self):
        for pitch in sorted(self.active):
            self.send(self.message('note_off',note=pitch,velocity=0,channel=0))
        self.send(self.message('control_change',control=123,value=0,channel=0))
        self.active.clear()


class MidiOutput:
    def __init__(self, source, port_name):
        try:
            import mido
            mido.set_backend('mido.backends.rtmidi')
            if port_name=='virtual':
                self.port=mido.open_output('Blob Grid',virtual=True)
            else:
                names=mido.get_output_names()
                if port_name not in names:
                    raise RuntimeError('MIDI port not found. Available: '+', '.join(names))
                self.port=mido.open_output(port_name)
        except ImportError as error:
            raise RuntimeError('Install MIDI support: .venv/bin/python -m pip install -r requirements.txt') from error
        self.name=self.port.name
        self.lock=threading.RLock()
        self.note_ons=0
        self.note_offs=0
        self.history=deque(maxlen=10)
        self.notes=MidiNotes(self._send,mido.Message)
        self.source=source
        self.error=None
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()

    def _send(self, message):
        self.port.send(message)
        if message.type in ('note_on','note_off'):
            with self.lock:
                if message.type=='note_on':
                    self.note_ons+=1
                else:
                    self.note_offs+=1
                self.history.append(dict(type=message.type,pitch=message.note,at=time.time()))

    def _run(self):
        try:
            while not self.stop.is_set():
                controls=self.source()
                with self.lock:
                    self.notes.update(controls)
                self.stop.wait(.01)
        except Exception as error:
            self.error=str(error)
        finally:
            try:
                with self.lock:self.notes.release()
            except Exception:pass

    def snapshot(self):
        with self.lock:
            return dict(mode='midi',phase='error' if self.error else 'ready',error=self.error,
                        backend='MIDI → '+self.name,midi_port=self.name,
                        generates_audio=False,
                        active_notes=sorted(self.notes.active),note_event=self.notes.event,note_on_count=self.note_ons,
                        note_off_count=self.note_offs,recent_events=list(self.history))

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
        self.port.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list',action='store_true',help='List MIDI destinations')
    args=parser.parse_args()
    import mido
    mido.set_backend('mido.backends.rtmidi')
    for name in mido.get_output_names():print(name)
