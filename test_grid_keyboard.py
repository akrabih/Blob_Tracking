"""Grid geometry, held/released events, native model controls and MIDI safety."""
import time
import unittest
import numpy as np
from grid_keyboard import GridKeyboard, grid_layout, draw_grid
from music_controls import MusicControls, validate_magenta_settings
from midi_output import MidiNotes


def frame(x=.1,y=.9,**patch):
    return dict(active=True,camera_x=x,camera_y=y,magenta={'grid_dwell_ms':0},**patch)


class GridTests(unittest.TestCase):
    def test_every_cell_center_matches_its_visible_note(self):
        for rows in range(1,5):
            for cols in range(1,7):
                settings=validate_magenta_settings(dict(grid_rows=rows,grid_cols=cols,grid_dwell_ms=0))
                layout=grid_layout(settings);grid=GridKeyboard()
                for cell in layout['cells']:
                    out=grid.update(dict(active=True,camera_x=(cell['col']+.5)/cols,
                        camera_y=(cell['row']+.5)/rows,magenta=settings))
                    self.assertEqual(out['note_pitches'],[cell['pitch']])
                    self.assertEqual(out['performance']['label'],cell['label'])
                    self.assertEqual(out['grid']['active_cell'],cell['index'])
                self.assertEqual(layout['cells'][-cols]['label'],'C3')

    def test_dwell_hysteresis_and_hold_without_retrigger(self):
        grid=GridKeyboard();value=frame();value['magenta']={'grid_dwell_ms':60}
        self.assertEqual(grid.update(value,0)['note_pitches'],[])
        one=grid.update(value,.06);self.assertEqual(one['note_pitches'],[48])
        for now in (.1,.5,3):self.assertEqual(grid.update(value,now)['note_event'],one['note_event'])
        value['camera_x']=.255
        self.assertEqual(grid.update(value,4)['note_event'],one['note_event'])
        value['camera_x']=.28
        self.assertEqual(grid.update(value,5)['note_event'],one['note_event'])
        two=grid.update(value,5.06)
        self.assertEqual(two['note_pitches'],[50]);self.assertEqual(two['note_event'],one['note_event']+1)

    def test_loss_invalid_coordinates_edges_and_reacquisition(self):
        grid=GridKeyboard();one=grid.update(frame())
        for value in (dict(frame(),active=False),frame(x=float('nan')),frame(x=1.1)):
            off=grid.update(value);self.assertEqual(off['note_pitches'],[])
            self.assertIsNone(off['grid']['active_cell'])
        self.assertEqual(grid.update(frame())['note_event'],one['note_event']+2)
        for x,y in [(0,0),(1,0),(0,1),(1,1)]:
            self.assertEqual(len(grid.update(frame(x,y))['note_pitches']),1)

    def test_reconfiguration_retunes_held_cell(self):
        grid=GridKeyboard();grid.update(frame())
        value=frame();value['magenta'].update(tonic='D',grid_octave=2,scale='minor')
        self.assertEqual(grid.update(value)['note_pitches'],[38])

    def test_all_supported_ranges_stay_inside_midi(self):
        for scale in ('major','minor','dorian','mixolydian','pentatonic'):
            layout=grid_layout(validate_magenta_settings(dict(tonic='B',scale=scale,grid_rows=4,grid_cols=6,grid_octave=4)))
            self.assertTrue(all(0<=c['pitch']<=127 for c in layout['cells']))
        for patch in (dict(grid_rows=5),dict(grid_cols=7),dict(grid_octave=5),dict(grid_dwell_ms=True),dict(grid_hysteresis=float('nan'))):
            with self.assertRaises(ValueError):validate_magenta_settings(patch)

    def test_jam_visible_white_keys_send_the_matching_midi_notes(self):
        settings=validate_magenta_settings(dict(grid_rows=2,grid_cols=5,grid_octave=4,
                                               tonic='C',scale='major',grid_dwell_ms=0))
        grid=GridKeyboard();sent=[]
        midi=MidiNotes(sent.append,lambda kind,**kw:dict(type=kind,**kw))
        for row,col,pitch in [(1,0,60),(1,1,62),(1,2,64),(1,3,65),(1,4,67),
                              (0,0,69),(0,1,71),(0,2,72),(0,3,74),(0,4,76)]:
            mapped=grid.update(dict(active=True,camera_x=(col+.5)/5,
                                   camera_y=(row+.5)/2,magenta=settings))
            midi.update(dict(mapped,active=True,updated_at=10,transport={'action':'play'}),10)
            self.assertEqual(sent[-1],dict(type='note_on',note=pitch,velocity=90,channel=0))
        midi.release()
        self.assertFalse(midi.active)

    def test_controls_use_raw_image_coordinates_and_release_during_selection(self):
        controls=MusicControls();controls.set_settings({'grid_dwell_ms':0})
        a=controls.update((155,400,10,10),(480,640),1)
        self.assertEqual(a['camera_x'],.25)
        self.assertEqual(a['grid']['active_cell'],13)
        self.assertEqual(a['note_pitches'],[50])
        self.assertEqual(a['performance_mode'],'grid')
        saved=a['magenta']
        b=controls.update((480,80,10,10),(480,640),2)
        self.assertEqual(b['grid']['active_cell'],3)
        self.assertEqual(b['magenta'],saved)
        off=controls.update(None,(480,640),3)
        self.assertEqual(off['note_pitches'],[])

    def test_highlight_is_on_same_cell_in_camera_image(self):
        grid=GridKeyboard().update(frame())['grid']
        image=draw_grid(np.zeros((480,640,3),np.uint8),grid)
        self.assertTrue(image[420,80].any())
        self.assertFalse(image[60,80].any())


class MidiTests(unittest.TestCase):
    def setUp(self):
        self.sent=[]
        self.midi=MidiNotes(self.sent.append,lambda kind,**kw:dict(type=kind,**kw))
        self.value=dict(updated_at=10,active=True,note_pitches=[48],note_event=1,transport={'action':'play'})

    def test_hold_cross_release_order_no_repeated_attack(self):
        self.midi.update(self.value,10)
        self.midi.update(self.value,10.1)
        self.assertEqual(len(self.sent),1)
        self.midi.update(dict(self.value,note_pitches=[50],note_event=2),10.2)
        self.assertEqual([(m['type'],m['note']) for m in self.sent],[('note_on',48),('note_off',48),('note_on',50)])

    def test_loss_stale_pause_mute_and_close_release(self):
        for patch in [dict(active=False),dict(updated_at=0),dict(output_muted=True),dict(transport={'action':'pause'})]:
            self.midi.update(self.value,10)
            self.midi.update(dict(self.value,**patch),10)
            self.assertEqual(self.sent[-1]['type'],'note_off')
            self.assertFalse(self.midi.active)
        self.midi.update(self.value,10);self.midi.release()
        self.assertEqual(self.sent[-1]['control'],123)
        self.assertFalse(self.midi.active)


if __name__=='__main__':unittest.main()
