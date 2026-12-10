import json
import tempfile
import unittest
import threading
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from standalone import attach
import previews


class HighlightPreviews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.state = {}
        self.app = FastAPI()
        attach(self.app, self.data, self.state, lambda p: {'w': 100, 'h': 100, 'duration': 30})
        self.routes = {r.path: r.endpoint for r in self.app.routes}
        (self.data / 'source.mp4').write_bytes(b'source')
        self.state['job'] = {'id': 'job', 'status': 'done', 'source_id': 'source',
                             'clips': [{'start': 2, 'end': 8, 'title': 'Moment'}]}
        (self.data / 'job.state.json').write_text(json.dumps(self.state['job']))

    def test_thumbnail_is_generated_from_selected_source_and_cached(self):
        def generate(command, **kwargs):
            self.assertEqual(command[command.index('-i') + 1], str(self.data / 'source.mp4'))
            self.assertEqual(command[command.index('-ss') + 1], '4.0')
            Path(command[-1]).write_bytes(b'jpeg')
        with patch('standalone.subprocess.run', side_effect=generate) as runner:
            first = self.routes['/highlight-thumbnail/{job}/{index}']('job', 0)
            second = self.routes['/highlight-thumbnail/{job}/{index}']('job', 0)
            self.assertEqual(Path(first.path).read_bytes(), b'jpeg')
            self.assertEqual(first.path, second.path)
            self.assertEqual(runner.call_count, 1)

    def test_highlights_skip_missing_source_and_reject_invalid_index(self):
        self.state['missing'] = {'status': 'done', 'source_id': 'missing', 'clips': [{'start': 0, 'end': 1}]}
        self.assertEqual([x['job'] for x in self.routes['/highlights']()], ['job'])
        with self.assertRaises(HTTPException) as error:
            self.routes['/highlight-thumbnail/{job}/{index}']('job', 3)
        self.assertEqual(error.exception.status_code, 404)

    def test_restart_recovers_export_jobs_as_interrupted(self):
        (self.data/'recover.state.json').write_text(json.dumps({'kind':'export','status':'running','recovery_settings':{'id':'source'}}))
        state={};app=FastAPI()
        attach(app,self.data,state,lambda p:{'w':100,'h':100,'duration':30})
        self.assertEqual(state['recover']['status'],'interrupted')
        self.assertEqual(state['recover']['recovery_settings']['id'],'source')

    def test_cached_preview_seeks_in_parallel_and_publishes_in_order(self):
        url='https://youtu.be/example'
        (self.data/'source.request.json').write_text(json.dumps({'url':url}))
        barrier=threading.Barrier(4);published=[]
        def generate(command,**kwargs):
            barrier.wait(timeout=5)
            Path(command[-1]).write_bytes(b'jpeg')
        with patch('previews.subprocess.run',side_effect=generate):
            previews.prepare(url,'previewjob',self.data,lambda p:{'w':100,'h':100,'duration':100},published.append)
        self.assertEqual([frame['time'] for frame in published[-1]['preview_frames']],[8,30,60,85])
        self.assertEqual(published[-1]['preview_status'],'ready')


if __name__ == '__main__':
    unittest.main()
