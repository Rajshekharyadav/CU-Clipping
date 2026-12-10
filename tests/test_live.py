import sys
import unittest
import tempfile
import threading
import time
from unittest.mock import patch
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live_session as L
import highlights


class Spike(unittest.TestCase):
    quiet = [3, 4, 2, 3, 5, 3, 4, 3, 2, 4] * 3

    def test_big_burst_is_a_spike(self):
        self.assertTrue(L.is_spike(30, self.quiet))

    def test_normal_chat_is_not(self):
        for c in (0, 3, 5, 7):
            self.assertFalse(L.is_spike(c, self.quiet), c)

    def test_needs_minimum_messages(self):
        self.assertFalse(L.is_spike(L.MIN_MSGS - 1, [0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 0] * 2))

    def test_needs_history(self):
        self.assertFalse(L.is_spike(50, [1, 2, 3]))
        self.assertFalse(L.is_spike(50, [0] * 30))

    def test_busy_chat_needs_a_bigger_jump(self):
        busy = [60, 70, 65, 80, 75, 62, 68, 71, 66, 74] * 3
        self.assertFalse(L.is_spike(90, busy))       # busy chat getting a bit busier
        self.assertTrue(L.is_spike(400, busy))

    def test_ratio_rule(self):
        # high variance chat: above mean + 2.5 sd is not enough unless also 2.5x the mean
        wild = [2, 40, 3, 45, 2, 38, 4, 42, 3, 41] * 3
        self.assertFalse(L.is_spike(60, wild))


class Targets(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(L.parse_target('kaicenat')[:2], ('twitch', 'kaicenat'))
        self.assertEqual(L.parse_target('https://www.twitch.tv/XQC')[:2], ('twitch', 'xqc'))
        self.assertEqual(L.parse_target('https://www.youtube.com/watch?v=hwSg39yIBGU')[:2], ('youtube', 'hwSg39yIBGU'))
        self.assertEqual(L.parse_target('https://youtu.be/hwSg39yIBGU')[:2], ('youtube', 'hwSg39yIBGU'))
        self.assertEqual(L.parse_target('https://www.youtube.com/live/hwSg39yIBGU')[:2], ('youtube', 'hwSg39yIBGU'))
        for bad in ('', 'ab', 'a b c', 'https://youtube.com/@name'):
            with self.assertRaises(ValueError):
                L.parse_target(bad)

class RecorderRecovery(unittest.TestCase):
    def test_recorder_command_has_bounded_open_and_playlist_retries(self):
        cmd=L.recorder_command('https://youtu.be/abcdefghijk')
        for flag in ('--retry-max','--retry-open','--stream-segment-attempts','--hls-playlist-reload-attempts'):
            self.assertGreater(int(cmd[cmd.index(flag)+1]),1)
        self.assertEqual(cmd[-2:],['https://youtu.be/abcdefghijk','best'])

    def test_error_messages_do_not_expose_signed_urls(self):
        secret='https://example.test/hls?sig=SECRET-TOKEN'
        for log,expected in ((f'ConnectTimeout: {secret}','timed out'),(f'HTTP 403 {secret}','denied'),(f'no streams found {secret}','No playable')):
            error=L.recorder_error(log)
            self.assertIn(expected,error)
            self.assertNotIn('SECRET-TOKEN',error)
            self.assertNotIn('example.test',error)

    def test_failed_start_surfaces_timeout_without_playback_url(self):
        with tempfile.TemporaryDirectory() as folder:
            class FailedProcess:
                def poll(self):return 1
            def start(command,stdout,stderr):
                stderr.write(b'ConnectTimeout at https://example.test/hls?sig=SECRET-TOKEN');stderr.flush()
                stdout.close();return FailedProcess()
            session=L.LiveSession(('youtube','abcdefghijk','https://youtu.be/abcdefghijk'),folder,lambda *args:None)
            with patch.object(L.subprocess,'Popen',side_effect=start):session._run()
            self.assertEqual(session.state['status'],'error')
            self.assertIn('timed out',session.state['error'])
            self.assertNotIn('SECRET-TOKEN',session.state['error'])

    def test_recorder_failure_after_recording_is_not_reported_as_normal_end(self):
        with tempfile.TemporaryDirectory() as folder:
            class FailedAfterStart:
                def __init__(self):self.calls=0
                def poll(self):
                    self.calls+=1
                    return None if self.calls<=2 else 1
            def start(command,stdout,stderr):
                stdout.write(b'recorded data');stdout.flush();stdout.close()
                stderr.write(b'Read timeout https://example.test/?sig=SECRET-TOKEN');stderr.flush()
                return FailedAfterStart()
            class Background:
                def __init__(self,*args,**kwargs):pass
                def start(self):pass
            session=L.LiveSession(('youtube','abcdefghijk','https://youtu.be/abcdefghijk'),folder,lambda *args:None)
            with patch.object(L.subprocess,'Popen',side_effect=start),patch.object(L.threading,'Thread',Background):session._run()
            self.assertEqual(session.state['status'],'error')
            self.assertEqual(session.state['stage'],'Recording interrupted')
            self.assertIn('timed out',session.state['error'])
            self.assertNotIn('SECRET-TOKEN',session.state['error'])

class Hype(unittest.TestCase):
    def test_hype_grows_with_chat_speed_and_is_capped(self):
        usual = 5.0           # messages per 10 s
        values = [L.hype_percent(m, usual) for m in (0, 15, 30, 60, 120, 600)]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[0], 0)
        self.assertEqual(values[-1], 100)
        self.assertTrue(all(0 <= v <= 100 for v in values))

    def test_quiet_chat_stays_low_even_with_no_baseline(self):
        self.assertLess(L.hype_percent(4, 0.0), 25)
        self.assertEqual(L.hype_percent(0, 0.0), 0)

    def test_four_times_the_usual_speed_is_peak(self):
        self.assertEqual(L.hype_percent(4 * 3 * 10, 10.0), 100)

    def test_busy_chat_at_its_normal_speed_is_not_peak(self):
        # a big streamer with ~80 messages per 10 s: normal speed is 25%, not 100%
        self.assertLessEqual(L.hype_percent(240, 80.0), 30)

    def test_first_seconds_use_the_absolute_scale(self):
        self.assertEqual(L.hype_percent(75, 0.0, history_buckets=1), 50)
        self.assertEqual(L.hype_percent(300, 0.0, history_buckets=2), 100)
        self.assertEqual(L.hype_percent(3, 0.0, history_buckets=0), 2)

    def test_labels(self):
        self.assertEqual([L.hype_label(x) for x in (0, 30, 60, 90)], ['quiet', 'building momentum', 'hot', 'peak viral hype'])

class Title(unittest.TestCase):
    def test_emoji_are_removed_and_text_kept(self):
        self.assertEqual(L.clean_title(chr(0x1F334) + 'PLAYING GTA 6 FOR THE FIRST TIME' + chr(0x1F334)), 'PLAYING GTA 6 FOR THE FIRST TIME')

    def test_hindi_and_punctuation_survive(self):
        self.assertEqual(L.clean_title('  Bhai  kya scene hai!! नमस्ते  '), 'Bhai kya scene hai!! नमस्ते')

    def test_length_cap_and_empty(self):
        self.assertEqual(len(L.clean_title('a' * 500)), 120)
        self.assertEqual(L.clean_title(None), '')

class ManualClips(unittest.TestCase):
    def test_partial_window_and_pending_work_survive_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            started=threading.Event();release=threading.Event();calls=[]
            def render(session,start,duration,why,feature):
                calls.append((start,duration));started.set();release.wait(3);return {'file':'clip'}
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,render)
            session.t0=time.time()-10;session.state['status']='recording'
            actual=session.clip_now(30)
            try:
                self.assertTrue(started.wait(2));self.assertGreaterEqual(actual,10);self.assertLess(actual,12)
                self.assertEqual(session.state['pending'],1)
                self.assertLess(calls[0][0],.1)
                session.stop();self.assertEqual(session.state['pending'],1)
                with self.assertRaises(RuntimeError):session.clip_now(15)
            finally:release.set()
            deadline=time.monotonic()+3
            while session.state['pending'] and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(session.state['pending'],0)
            self.assertEqual(session.state['clips'][0]['file'],'clip')

class FourHighlights(unittest.TestCase):
    def test_automatic_scan_starts_once_after_recording_time(self):
        with tempfile.TemporaryDirectory() as folder:
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *a:None)
            session.auto_highlights=True;session.highlight_selector=lambda *a:[];session.state['status']='recording'
            def started(selector):session.state['highlights']={'status':'done','completed':4}
            with patch.object(session,'now',return_value=64),patch.object(session,'find_highlights',side_effect=started) as find:
                session.maybe_start_highlights();find.assert_not_called()
            with patch.object(session,'now',return_value=70),patch.object(session,'find_highlights',side_effect=started) as find:
                session.maybe_start_highlights();session.maybe_start_highlights();self.assertEqual(find.call_count,1)

    def test_recording_loop_triggers_highlights_without_browser(self):
        with tempfile.TemporaryDirectory() as folder:
            class Recorder:
                def __init__(self):self.calls=0
                def poll(self):
                    self.calls+=1
                    return None if self.calls<=2 else 0
            def start(command,stdout,stderr):
                stdout.write(b'recording');stdout.flush();return Recorder()
            class Background:
                def __init__(self,*args,**kwargs):pass
                def start(self):pass
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *a:None)
            session.auto_highlights=True;session.highlight_selector=lambda *a:[]
            with patch.object(L.subprocess,'Popen',side_effect=start),patch.object(L.threading,'Thread',Background),patch.object(L.time,'sleep'),patch.object(session,'now',return_value=70),patch.object(session,'find_highlights') as find:
                session._run()
                find.assert_called_once_with(session.highlight_selector)

    def test_automatic_retry_is_bounded_and_stop_prevents_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *a:None)
            session.auto_highlights=True;session.highlight_selector=lambda *a:[];session.state['status']='recording'
            with patch.object(session,'now',side_effect=[70,70,91,91,112,112,140]),patch.object(session,'find_highlights',side_effect=RuntimeError('not ready')) as find:
                for _ in range(4):session.maybe_start_highlights()
                self.assertEqual(find.call_count,3)
                self.assertEqual(session.state['highlights']['status'],'error')
            session.stop()
            with patch.object(session,'find_highlights') as find:
                session.maybe_start_highlights();find.assert_not_called()
    def test_best_four_windows_are_distinct_even_with_flat_activity(self):
        windows=highlights._disjoint_windows(np.zeros(62),62,15,4)
        self.assertEqual(len(windows),4)
        starts=sorted(start for start,_ in windows)
        self.assertTrue(all(b>=a+15 for a,b in zip(starts,starts[1:])))
        self.assertLessEqual(starts[-1]+15,62)

    def test_best_windows_use_global_score_not_greedy_peaks(self):
        scores=np.array([0,5,0,9,0,5,0,0,0,0,0,0],dtype=float)
        windows=highlights._disjoint_windows(scores,12,3,2)
        self.assertEqual(sum(scores[center] for _,center in windows),10)

    def test_waits_for_enough_footage_and_reports_missing_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *a:None)
            with self.assertRaisesRegex(RuntimeError,'not available'):session.find_highlights(lambda *a:[])
            session.rec.write_bytes(b'recording');session.t0=time.time()-20;session.state['status']='recording'
            with self.assertRaisesRegex(RuntimeError,'65 seconds'):session.find_highlights(lambda *a:[])

    def test_renders_four_and_prevents_duplicate_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            entered=threading.Event();release=threading.Event();calls=[]
            def select(path,duration):
                entered.set();release.wait(3)
                return [{'start':i*15,'end':(i+1)*15,'reason':'motion'} for i in range(4)]
            def render(session,start,duration,why,feature):
                calls.append((start,duration));return {'file':'clip'+str(len(calls))}
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,render)
            session.rec.write_bytes(b'recording');session.t0=time.time()-70;session.state['status']='recording'
            result=session.find_highlights(select)
            try:
                self.assertEqual(result['target'],4);self.assertTrue(entered.wait(2))
                self.assertEqual(session.state['pending'],1)
                with self.assertRaisesRegex(RuntimeError,'already'):session.find_highlights(select)
            finally:release.set()
            deadline=time.monotonic()+4
            while session.state['pending'] and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(session.state['highlights']['status'],'done')
            self.assertEqual(session.state['highlights']['completed'],4)
            self.assertEqual([clip['highlight_rank'] for clip in session.state['clips']],[1,2,3,4])
            self.assertEqual(calls,[(0,15),(15,15),(30,15),(45,15)])

    def test_partial_render_failure_is_visible_and_remaining_clips_finish(self):
        with tempfile.TemporaryDirectory() as folder:
            def render(session,start,*args):
                if start==15:raise RuntimeError('encoder failed')
                return {'file':'clip'+str(start)}
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,render)
            session.rec.write_bytes(b'recording');session.t0=time.time()-70;session.state['status']='recording'
            session.find_highlights(lambda *args:[{'start':i*15,'end':i*15+15} for i in range(4)])
            deadline=time.monotonic()+4
            while session.state['pending'] and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(session.state['highlights']['completed'],3)
            self.assertIn('encoder failed',session.state['highlights']['errors'][0])

    def test_waits_for_minimum_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *args:None)
            session.t0=time.time();session.state['status']='recording'
            with self.assertRaisesRegex(RuntimeError,'5 seconds'):session.clip_now(15)

    def test_delayed_clip_is_counted_before_it_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            done=threading.Event()
            session=L.LiveSession(('twitch','example','https://twitch.tv/example'),folder,lambda *args:(done.set() or {'file':'clip'}))
            session._schedule_cut(0,5,'spike',1,delay=.1)
            self.assertEqual(session.state['pending'],1)
            session.stop();self.assertTrue(done.wait(2))
            deadline=time.monotonic()+2
            while session.state['pending'] and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(session.state['pending'],0)


if __name__ == '__main__':
    unittest.main()
