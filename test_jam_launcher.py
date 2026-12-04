"""Jam startup, saved grid isolation and note release on interrupted tests."""
import json
from pathlib import Path
from io import StringIO
import tempfile
import unittest
from unittest.mock import Mock, patch

import jam_launcher


class JamLauncherTests(unittest.TestCase):
    def test_waits_for_jams_destination_after_opening_the_app(self):
        midi=Mock()
        midi.get_output_names.side_effect=[[],['Other port'],[jam_launcher.JAM_PORT]]
        with patch('jam_launcher.time.sleep'):
            self.assertEqual(jam_launcher.wait_for_jam(midi),jam_launcher.JAM_PORT)

    def test_reports_missing_destination(self):
        midi=Mock()
        midi.get_output_names.return_value=[]
        with self.assertRaisesRegex(RuntimeError,'did not create its MIDI input'):
            jam_launcher.wait_for_jam(midi,timeout=0)

    def test_isolated_settings_match_visible_keys_and_preserve_edits(self):
        from music_controls import MusicControls
        from grid_keyboard import grid_layout
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'jam.json'
            jam_launcher.initialize_settings(path)
            controls=MusicControls(settings_file=path)
            pitches=sorted(c['pitch'] for c in grid_layout(controls.magenta)['cells'])
            self.assertEqual(pitches,[60,62,64,65,67,69,71,72,74,76])
            controls.set_settings({'grid_rows':1})
            before=path.read_bytes()
            jam_launcher.initialize_settings(path)
            self.assertEqual(path.read_bytes(),before)

    def test_existing_settings_keep_grid_values_and_drop_legacy_model_fields(self):
        from music_controls import MusicControls
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'jam.json'
            prior = {'grid_rows': 3, 'grid_octave': 2, 'prompt_slots': [], 'temperature': 1.3}
            path.write_text(json.dumps(prior), encoding='utf-8')
            controls = MusicControls(settings_file=path)
            self.assertEqual(controls.magenta['grid_rows'], 3)
            self.assertEqual(controls.magenta['grid_octave'], 2)
            self.assertNotIn('prompt_slots', controls.magenta)
            controls.set_settings({'grid_dwell_ms': 100})
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(saved['grid_rows'], 3)
            self.assertEqual(saved['grid_dwell_ms'], 100)
            self.assertNotIn('temperature', saved)

    def test_existing_matching_tracker_is_reused(self):
        state={'runtime':{'mode':'midi','midi_port':jam_launcher.JAM_PORT,'error':None}}
        with patch('jam_launcher.existing_tracker',return_value=state), \
                patch('jam_launcher.subprocess.run'), \
                patch('jam_launcher.webbrowser.open') as browser, \
                patch('jam_launcher.os.execv') as start:
            self.assertEqual(jam_launcher.main([]),0)
            start.assert_not_called()
            browser.assert_called_once_with('http://127.0.0.1:8765/')

    def test_other_tracker_is_not_overwritten(self):
        with patch('jam_launcher.existing_tracker',return_value={'runtime':{'mode':'local-magenta'}}):
            with self.assertRaisesRegex(RuntimeError,'already running'):
                jam_launcher.main([])

    def test_audio_and_cloud_overrides_are_rejected_before_opening_any_app(self):
        for options in (['--audio','local'],['--bridge'],['--bridge-url=https://example.com'],
                        ['--runtime-status-file','other-model.json']):
            with self.subTest(options=options), patch('jam_launcher.subprocess.run') as launch, \
                    patch('sys.stderr',new_callable=StringIO):
                with self.assertRaises(SystemExit) as stopped:
                    jam_launcher.main(options)
                self.assertEqual(stopped.exception.code,2)
                launch.assert_not_called()

    def test_stop_does_not_launch_camera_or_open_jam(self):
        with patch('jam_launcher.existing_tracker',return_value=None), \
                patch('jam_launcher.subprocess.run') as command, \
                patch('jam_launcher.os.execv') as camera:
            jam_launcher.main(['--stop'])
            camera.assert_not_called()
            if jam_launcher.sys.platform=='darwin':
                self.assertEqual(command.call_args.args[0][0],'osascript')
                self.assertIn('is running',command.call_args.args[0][-1])

    def test_controller_launch_has_only_midi_and_disables_audio(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('jam_launcher.existing_tracker',return_value=None), \
                patch('jam_launcher.os.execv') as execute:
            jam_launcher.main(['--midi-port','virtual','--settings-file',str(Path(directory)/'settings.json')])
            arguments=execute.call_args.args[1]
            self.assertNotIn('--audio', arguments)
            self.assertEqual(arguments[arguments.index('--midi-port')+1],'virtual')
            self.assertFalse(any(a.startswith('--bridge') or a=='--runtime-status-file' for a in arguments))

    def test_interrupted_note_check_always_releases(self):
        port=Mock()
        port.__enter__=Mock(return_value=port)
        port.__exit__=Mock(return_value=False)
        with patch('mido.open_output',return_value=port), \
                patch('jam_launcher.time.sleep',side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            jam_launcher.test_notes(jam_launcher.JAM_PORT)
        messages=[call.args[0] for call in port.send.call_args_list]
        self.assertEqual([(m.type,getattr(m,'note',None)) for m in messages[:2]],
                         [('note_on',62),('note_off',62)])
        self.assertEqual(messages[-1].control,123)


if __name__=='__main__':
    unittest.main()
