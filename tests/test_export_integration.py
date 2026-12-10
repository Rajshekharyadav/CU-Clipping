"""Real FFmpeg export and saved-edit smoke tests against isolated data."""
import json
import importlib
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

class ExportIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.data=Path(cls.tmp.name)
        cls.old_env={key:os.environ.get(key) for key in ('NEONCLIPPING_DATA_DIR','NEONCLIPPING_NO_AUTOUPDATE')}
        cls.old_app=sys.modules.pop('app',None)
        os.environ['NEONCLIPPING_DATA_DIR']=str(cls.data)
        os.environ['NEONCLIPPING_NO_AUTOUPDATE']='1'
        import app
        cls.app=app
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=15:duration=4','-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(cls.data/'source.mp4')],check=True)

    @classmethod
    def tearDownClass(cls):
        cls.app.app.processing_queue.close();cls.tmp.cleanup()
        sys.modules.pop('app',None)
        if cls.old_app is not None:sys.modules['app']=cls.old_app
        for key,value in cls.old_env.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value

    def wait(self,job):
        deadline=time.monotonic()+90
        while self.app.state[job]['status']=='running' and time.monotonic()<deadline:time.sleep(.1)
        result=self.app.state[job]
        self.assertEqual(result['status'],'done',result)
        return result

    def test_export_and_saved_edit(self):
        settings={'id':'source','start':0,'end':3,'layout':'stack','top':.32,'aspect':'vertical','resolution':720,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':True,'caption_style':'clean','words':[{'start':.2,'end':1,'text':'Hello'}],'title':'Smoke test'}
        first=self.wait(self.app.export(settings)['job'])
        self.assertTrue((self.data/(first['file']+'.mp4')).is_file())
        self.assertEqual(first['caption_words'],1)
        self.assertEqual(self.app.probe(self.data/(first['file']+'.mp4'))['h'],1280)
        self.app.state[first['file']]['status']='interrupted'
        self.assertEqual(self.app.retry_export(first['file'])['job'],first['file'])
        self.assertEqual(self.app.state[first['file']]['status'],'done')
        second=self.wait(self.app.export({**settings,'start':.5,'end':3.5,'title':'Second clip'})['job'])
        endpoint=next(route.endpoint for route in self.app.app.routes if getattr(route,'path','')=='/clips/reedit')
        result=self.wait(endpoint({'file':first['file'],'scope':'video','changes':{'caption_style':'bold'}})['job'])
        self.assertEqual(len(result['clips']),2)
        edited=next(clip['file'] for clip in result['clips'] if clip['previous']==first['file'])
        self.assertTrue((self.data/(edited+'.mp4')).is_file())
        self.assertTrue(any(clip['previous']==second['file'] for clip in result['clips']))
        self.assertEqual(json.loads((self.data/(first['file']+'.json')).read_text())['superseded_by'],edited)

    def test_export_without_audio_across_layouts(self):
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=10:duration=1','-c:v','libx264','-pix_fmt','yuv420p',str(self.data/'silent.mp4')],check=True)
        settings={'id':'silent','start':0,'end':.8,'top':.32,'aspect':'vertical','resolution':720,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':False}
        for layout in ('blur','fill','circle','pip_tl','side'):
            with self.subTest(layout=layout):
                result=self.wait(self.app.export({**settings,'layout':layout})['job'])
                self.assertTrue((self.data/(result['file']+'.mp4')).is_file())
                self.assertEqual(self.app.probe(self.data/(result['file']+'.mp4'))['h'],1280)
                self.assertFalse((self.data/(result['file']+'.ass')).exists())

    def test_uncaptioned_export_keeps_hook(self):
        settings={'id':'source','start':0,'end':1,'layout':'fill','top':.32,'aspect':'vertical','resolution':720,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':False,'hook':'TEST HEADING'}
        result=self.wait(self.app.export(settings)['job'])
        self.assertIn('TEST HEADING',(self.data/(result['file']+'.ass')).read_text(encoding='utf-8'))

    def test_live_fast_and_caption_failure_render_real_clip(self):
        stream=self.data/'stream.ts'
        subprocess.run(['ffmpeg','-y','-v','error','-i',str(self.data/'source.mp4'),'-c','copy','-f','mpegts',str(stream)],check=True)
        opts={'layout':'fill','aspect':'vertical','resolution':720,'top':.32,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':False}
        session=SimpleNamespace(opts=opts,rec=stream,state={'title':''},now=lambda:5)
        with patch.object(self.app,'transcribe',side_effect=AssertionError('Fast mode must not transcribe')),patch('smart._model',side_effect=AssertionError('No text to score')):
            fast=self.app.live_render(session,0,3,'test',None)
        self.assertTrue((self.data/(fast['file']+'.mp4')).is_file())
        self.assertIsNone(fast['axes']['words'])
        session.opts={**opts,'captions':True}
        with patch.object(self.app,'transcribe',side_effect=RuntimeError('speech unavailable')),patch('smart._model',side_effect=AssertionError('No text to score')):
            fallback=self.app.live_render(session,0,3,'test',None)
        self.assertIn('speech unavailable',fallback['caption_warning'])
        self.assertTrue((self.data/(fallback['file']+'.mp4')).is_file())

    def test_four_live_highlights_from_recorded_transport_stream(self):
        import live_session
        session=live_session.LiveSession(('twitch','example','https://twitch.tv/example'),self.data,self.app.live_render)
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=4:duration=64',
                        '-c:v','libx264','-preset','ultrafast','-g','4','-f','mpegts',str(session.rec)],check=True)
        session.opts={'layout':'fill','aspect':'vertical','resolution':720,'top':.32,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':False}
        session.t0=time.time()-70;session.state.update(status='recording',elapsed=70)
        session.auto_highlights=True;session.highlight_selector=lambda path,elapsed:self.app.select_live_highlights(session,path,elapsed)
        self.app.LIVE[session.id]=session
        try:
            session.maybe_start_highlights()
            self.assertEqual(session.state['highlights']['target'],4)
            deadline=time.monotonic()+120
            while session.state['pending'] and time.monotonic()<deadline:time.sleep(.1)
            self.assertEqual(session.state['highlights']['status'],'done',session.state['highlights'])
            self.assertEqual(session.state['highlights']['completed'],4)
            clips=session.state['clips'];self.assertEqual(len(clips),4)
            self.assertEqual([clip['highlight_rank'] for clip in clips],[1,2,3,4])
            self.assertTrue(all((self.data/(clip['file']+'.mp4')).is_file() for clip in clips))
            intervals=sorted((clip['start'],clip['end']) for clip in clips)
            self.assertTrue(all(b[0]>=a[1] for a,b in zip(intervals,intervals[1:])))
        finally:self.app.LIVE.pop(session.id,None)

    def test_probe_cache_invalidates_on_file_change(self):
        path=self.data/'probe-cache.mp4';path.write_bytes(b'one')
        output=json.dumps({'streams':[{'codec_type':'video','width':320,'height':180}],'format':{'duration':'1.0'}})
        with patch.object(self.app.subprocess,'run',return_value=subprocess.CompletedProcess([],0,stdout=output)) as run:
            first=self.app.probe(path);first['w']=1
            self.assertEqual(self.app.probe(path)['w'],320)
            self.assertEqual(run.call_count,1)
            path.write_bytes(b'changed size')
            self.app.probe(path)
            self.assertEqual(run.call_count,2)

    def test_restart_resumes_only_unfinished_batch_clip(self):
        settings={'id':'source','start':0,'end':1,'layout':'fill','top':.32,'aspect':'vertical','resolution':720,'cam':{'x':0,'y':0,'w':.3,'h':.3},'game':{'x':0,'y':0,'w':1,'h':1},'captions':False,'words':[],'title':'Recovery'}
        original={'source':'source','settings':settings,'result':{'status':'done'}}
        for name in ('restarta','restartb'):
            (self.data/(name+'.json')).write_text(json.dumps(original),encoding='utf-8')
            shutil.copyfile(self.data/'source.mp4',self.data/(name+'.mp4'))
        child={'source':'source','settings':{**settings,'_reedit_recovery':'restartcase:0'},'result':{'status':'done','file':'recoveredfirst','srt':None}}
        (self.data/'recoveredfirst.json').write_text(json.dumps(child),encoding='utf-8')
        shutil.copyfile(self.data/'source.mp4',self.data/'recoveredfirst.mp4')
        items=[{'file':name,'settings':settings} for name in ('restarta','restartb')]
        (self.data/'restartcase.state.json').write_text(json.dumps({'id':'restartcase','kind':'reedit','status':'running','recovery_items':items,'clips':[],'total':2}),encoding='utf-8')
        self.app.app.processing_queue.close()
        importlib.reload(self.app)
        self.assertEqual(self.app.state['restartcase']['status'],'interrupted')
        endpoint=next(route.endpoint for route in self.app.app.routes if getattr(route,'path','')=='/clips/reedit/{job}/retry')
        endpoint('restartcase');result=self.wait('restartcase')
        self.assertEqual(len(result['clips']),2)
        self.assertEqual(result['clips'][0]['file'],'recoveredfirst')
        self.assertNotEqual(result['clips'][1]['file'],'recoveredfirst')
        self.assertTrue((self.data/(result['clips'][1]['file']+'.mp4')).is_file())

if __name__=='__main__':unittest.main()
