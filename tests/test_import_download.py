import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('NEONCLIPPING_NO_AUTOUPDATE','1')
from fastapi import FastAPI
from standalone import attach

class ImportDownload(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name);self.state={'a':{},'b':{}}
        self.app=FastAPI();attach(self.app,self.data,self.state,lambda p:{'w':320,'h':180,'duration':3})

    def test_same_source_is_downloaded_once_and_merged_file_is_used(self):
        calls=[];started=threading.Event()
        class FakeDownloader:
            def __init__(self,opts):self.opts=opts
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def download(self,urls):
                calls.append(self.opts);started.set();time.sleep(.15)
                directory=Path(self.opts['outtmpl']).parent
                (directory/'source.f137.mp4').write_bytes(b'video only')
                (directory/'source.mp4').write_bytes(b'merged video and audio')
        with patch('standalone.ytdl.YDL',FakeDownloader):
            with ThreadPoolExecutor(max_workers=2) as executor:
                first=executor.submit(self.app.neon['download'],'https://youtu.be/example','a',720)
                self.assertTrue(started.wait(2))
                second=executor.submit(self.app.neon['download'],'https://youtu.be/example','b',720)
                one,two=first.result(timeout=5),second.result(timeout=5)
        self.assertEqual(len(calls),1)
        self.assertEqual(one,two)
        self.assertEqual(one[1].read_bytes(),b'merged video and audio')
        self.assertEqual(calls[0]['concurrent_fragment_downloads'],8)
        self.assertIn('height<=720',calls[0]['format'])

    def test_failed_download_does_not_block_retry(self):
        calls=[]
        class FakeDownloader:
            def __init__(self,opts):self.opts=opts
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def download(self,urls):
                calls.append(1)
                if len(calls)==1:raise RuntimeError('network error')
                (Path(self.opts['outtmpl']).parent/'source.mp4').write_bytes(b'merged')
        with patch('standalone.ytdl.YDL',FakeDownloader):
            with self.assertRaisesRegex(RuntimeError,'network error'):
                self.app.neon['download']('https://youtu.be/example','a',1080)
            result=self.app.neon['download']('https://youtu.be/example','b',1080)
        self.assertEqual(result[1].read_bytes(),b'merged')

    def test_link_passes_requested_quality(self):
        calls=[]
        class FakeDownloader:
            def __init__(self,opts):self.opts=opts
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def download(self,urls):
                calls.append(self.opts)
                (Path(self.opts['outtmpl']).parent/'source.mp4').write_bytes(b'merged')
        class InlineThread:
            def __init__(self,target,daemon):self.target=target
            def start(self):self.target()
        endpoint=next(route.endpoint for route in self.app.routes if getattr(route,'path','')=='/link')
        with patch('standalone.ytdl.YDL',FakeDownloader), patch('standalone.prepare'), patch('standalone.threading.Thread',InlineThread):
            job=endpoint({'url':'https://youtu.be/example','source_height':720})['job']
        self.assertEqual(self.state[job]['status'],'done')
        self.assertIn('height<=720',calls[0]['format'])

    def test_real_ytdlp_import_from_local_http(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        payload=b'local-video-data'*4096
        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(200);self.send_header('Content-Type','video/mp4');self.send_header('Content-Length',str(len(payload)));self.end_headers()
            def do_GET(self):
                self.do_HEAD();self.wfile.write(payload)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            result=self.app.neon['download'](f'http://127.0.0.1:{server.server_port}/video.mp4','a',720)
            self.assertEqual(result[1].read_bytes(),payload)
        finally:
            server.shutdown();server.server_close();worker.join()

if __name__=='__main__':unittest.main()
