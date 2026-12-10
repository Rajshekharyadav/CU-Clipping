"""Exercise browser-like reset and subsequent ranged media request on Windows."""
import http.client
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

@unittest.skipUnless(sys.platform == 'win32', 'Windows transport regression')
class WindowsDisconnect(unittest.TestCase):
    def test_range_after_client_reset(self):
        root=Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryFile(mode='w+t',encoding='utf-8') as log:
            data=Path(folder);payload=b'0123456789'*(1024*1024)
            (data/'testclip.mp4').write_bytes(payload)
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            env={**os.environ,'NEONCLIPPING_DATA_DIR':str(data),'NEONCLIPPING_PORT':str(port),'NEONCLIPPING_NO_AUTOUPDATE':'1'}
            process=subprocess.Popen([sys.executable,'-u',str(root/'app.py')],cwd=str(root),env=env,stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+50
                while True:
                    try:
                        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
                        conn.request('GET','/healthz');response=conn.getresponse();response.read();conn.close()
                        self.assertEqual(response.status,200);break
                    except OSError:
                        if process.poll() is not None or time.monotonic()>deadline:raise
                        time.sleep(.2)
                for _ in range(5):
                    sock=socket.create_connection(('127.0.0.1',port),timeout=5)
                    sock.sendall(b'GET /media/testclip HTTP/1.1\r\nHost: localhost\r\nRange: bytes=0-\r\n\r\n')
                    sock.recv(256)
                    sock.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack('hh',1,0));sock.close()
                conn=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
                conn.request('GET','/media/testclip',headers={'Range':'bytes=10-19'})
                response=conn.getresponse();self.assertEqual(response.status,206)
                self.assertEqual(response.read(),payload[10:20]);conn.close()
                time.sleep(.5);log.seek(0);output=log.read()
                self.assertNotIn('_call_connection_lost',output)
                self.assertNotIn('WinError 10054',output)
            finally:
                process.terminate();process.wait(timeout=15)

if __name__=='__main__':unittest.main()
