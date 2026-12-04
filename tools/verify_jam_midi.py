"""Exercise real CSRT camera-grid output through real CoreMIDI loopback.

No sound is played. A real virtual MIDI receiver checks the camera process's
note-ons, note-offs, pauses and shutdown. This does not inspect Jam's native UI.
"""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def read(base,path='/controls'):
    with urlopen(base+path,timeout=2) as response:
        return json.load(response)


def post(base,path,value):
    request=Request(base+path,data=json.dumps(value).encode(),
                    headers={'Content-Type':'application/json'},method='POST')
    with urlopen(request,timeout=2) as response:
        return json.load(response)


def wait_for(predicate,timeout=10):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.02)
    raise AssertionError('Timed out waiting for MIDI/camera transition')


def verify_ui(base):
    from playwright.sync_api import sync_playwright,expect
    errors=[]
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch()
        page=browser.new_page(viewport={'width':1360,'height':1000})
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(base)
        expect(page.locator('#camera-preview')).to_be_visible(timeout=15000)
        expect(page.locator('#jam-instrument')).to_be_visible()
        expect(page.locator('.mixer-panel')).to_be_hidden()
        expect(page.locator('#reset')).to_be_hidden()
        expect(page.locator('#mix-metric')).to_be_hidden()
        expect(page.locator('#play')).to_have_text('Pause notes')
        expect(page.locator('#key-strip .key')).to_have_count(10)
        assert page.locator('#key-strip .key').all_text_contents()==['C4','D4','E4','F4','G4','A4','B4','C5','D5','E5']
        page.locator('#advanced-title').click()
        expect(page.locator('#temperature')).to_be_hidden()
        expect(page.locator('#note_guidance')).to_be_hidden()
        expect(page.locator('#drums')).to_be_hidden()
        expect(page.locator('#grid_dwell_ms')).to_be_visible()
        page.locator('#grid_dwell_ms').evaluate("el=>{el.value='100';el.dispatchEvent(new Event('input',{bubbles:true}));}")
        page.locator('#save-grid').click()
        expect(page.locator('#grid-save-status')).to_contain_text('Grid saved')
        assert read(base,'/settings')['magenta']['grid_dwell_ms']==100
        assert not errors,errors
        browser.close()
    return dict(passed=True,browser_errors=errors,checked=['Jam sound owner displayed','MIDI-only controls',
               'exact C4–E5 piano labels','note output transport','grid settings save'])


def verify(browser=False):
    import mido
    from jam_launcher import initialize_settings
    mido.set_backend('mido.backends.rtmidi')
    output=ROOT/'tmp/jam-midi-verification'
    output.mkdir(parents=True,exist_ok=True)
    events=[]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    receiver_name=f'Blob Grid Verification {port}'
    with mido.open_input(receiver_name,virtual=True) as receiver, \
            tempfile.TemporaryDirectory() as directory, \
            (output/'camera.log').open('w') as log:
        settings=Path(directory)/'settings.json'
        audit=Path(directory)/'loaded-modules.json'
        initialize_settings(settings)
        wrapper=('import json,runpy,sys\nfrom pathlib import Path\naudit=Path(sys.argv[1])\n'
                 'app=sys.argv[2]\nsys.argv=sys.argv[2:]\ntry:\n'
                 '    runpy.run_path(app,run_name="__main__")\nfinally:\n'
                 '    audit.write_text(json.dumps(sorted(sys.modules)))\n')
        process=subprocess.Popen([sys.executable,'-u','-c',wrapper,str(audit),str(ROOT/'app.py'),'--demo','--headless',
            '--midi-port',receiver_name,'--start-playing',
            '--settings-file',str(settings),'--controls-port',str(port)],cwd=ROOT,stdout=log,stderr=log)
        active=set()

        def drain():
            for message in receiver.iter_pending():
                if message.type not in ('note_on','note_off'):continue
                events.append(dict(type=message.type,pitch=message.note,channel=message.channel))
                if message.type=='note_on':
                    assert not active, f'Overlapping/repeated notes: {active}, {message}'
                    active.add(message.note)
                else:
                    assert message.note in active, f'Unmatched note-off: {message}'
                    active.remove(message.note)

        def started():
            if process.poll() is not None:raise RuntimeError('Camera stopped; see camera.log')
            try:return read(base).get('active')
            except OSError:return False

        try:
            wait_for(started,20)
            state=read(base)
            assert state['transport']['action']=='play'
            assert state['runtime']['midi_port']==receiver_name
            assert state['runtime']['generates_audio'] is False
            browser_report=verify_ui(base) if browser else None
            allowed={60,62,64,65,67,69,71,72,74,76}
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                drain()
                time.sleep(.02)
            assert len({e['pitch'] for e in events if e['type']=='note_on'})>=3,events
            assert all(e['pitch'] in allowed and e['channel']==0 for e in events),events
            # Freeze the synthetic camera in one region: no repeated attacks.
            post(base,'/settings',{'grid_rows':1,'grid_cols':1,'grid_dwell_ms':0})
            def holding_c():
                state=read(base)
                drain()
                runtime=state['runtime']
                return (state['grid']['rows']==1 and state['grid']['cols']==1
                        and runtime['note_event']==state['note_event'] and active=={60}
                        and sum(e['type']=='note_on' for e in events)==runtime['note_on_count'])
            wait_for(holding_c)
            attacks=sum(e['type']=='note_on' for e in events)
            time.sleep(.6)
            drain()
            assert sum(e['type']=='note_on' for e in events)==attacks
            # Mute and pause must release without changing the grid.
            for path,off,on in [('/playback',{'muted':True},{'muted':False}),
                                ('/performance',{'action':'pause'},{'action':'play'})]:
                post(base,path,off)
                def released():
                    drain()
                    return not active
                wait_for(released)
                post(base,path,on)
                wait_for(holding_c)
            runtime=read(base)['runtime']
            assert runtime['active_notes']==[60]
            assert runtime['note_on_count']>0
            # Normal exit while a key is held must send its final note-off.
            post(base,'/quit',{})
            process.wait(timeout=5)
            drain()
            assert not active
            assert process.returncode==0
            model_modules={'local_audio','local_magenta','local_magenta_backend','local_magenta_mlx_backend',
                           'music_rnn_backend','music_lyria','native_music_player','hosted_magenta_backend',
                           'cloud_server','remote_bridge'}
            loaded=set(json.loads(audit.read_text()))
            assert not loaded & model_modules, sorted(loaded & model_modules)
            report=dict(passed=True,route='Real CSRT → grid → CoreMIDI virtual receiver',
                        note_presses=sum(e['type']=='note_on' for e in events),browser=browser_report,
                        music_engine_modules_loaded=sorted(loaded & model_modules),
                        checked=['visible grid pitches match received MIDI','note-off before next note-on',
                                 'held region has no repeated attacks','mute release','pause release',
                                 'resume','shutdown release','sent-note diagnostics','no audio engine or cloud bridge loaded'],events=events)
            (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps(report,indent=2))
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser',action='store_true',help='Also verify the MIDI-only browser panel with Playwright')
    verify(parser.parse_args().browser)
