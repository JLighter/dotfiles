"""Tests de tv-cast. Chaque test cite le critère d'acceptation (AC-TV-xx) qu'il prouve ;
les critères sont listés en tête de dot_local/bin/executable_tv-cast.

La télé est remplacée par un faux MediaRenderer DLNA (serveur HTTP local qui parle
le même protocole), la capture par un processus qui émet des octets, et, pour les
tests de la ligne de commande, `hyprctl` et `gpu-screen-recorder` par de faux
exécutables placés en tête du PATH. On vérifie le comportement observable depuis
l'extérieur, jamais l'état interne. Aucun réseau : tout passe par la boucle locale.

Lancement : python3 -I -B tests/test_tv_cast.py
"""
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import importlib.util
import json
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "dot_local" / "bin" / "executable_tv-cast"
PLUGIN = ROOT / "dot_config" / "omarchy" / "plugins" / "local.menubar"

# Le script n'a pas d'extension .py : chezmoi le déploie en ~/.local/bin/tv-cast.
_loader = SourceFileLoader("tv_cast", str(SCRIPT))
tv_cast = importlib.util.module_from_spec(importlib.util.spec_from_loader("tv_cast", _loader))
sys.modules["tv_cast"] = tv_cast  # les dataclasses retrouvent leur module par ce registre
_loader.exec_module(tv_cast)

Cast, End, Hub, Monitor, Renderer = (tv_cast.Cast, tv_cast.End, tv_cast.Hub,
                                     tv_cast.Monitor, tv_cast.Renderer)

FAKE_CAPTURE = [sys.executable, "-c",
                "import sys,time\n"
                "while True:\n"
                "    sys.stdout.buffer.write(b'G' * 188 * 64)\n"
                "    sys.stdout.buffer.flush()\n"
                "    time.sleep(0.01)\n"]
SHORT_CAPTURE = [sys.executable, "-c",
                 "import sys,time\n"
                 "for _ in range(40):\n"
                 "    sys.stdout.buffer.write(b'G' * 188 * 64)\n"
                 "    sys.stdout.buffer.flush()\n"
                 "    time.sleep(0.01)\n"]
SILENT_CAPTURE = [sys.executable, "-c", "import time; time.sleep(30)"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_is_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_until(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class FakeRenderer:
    """Faux MediaRenderer : enregistre les actions reçues et simule les états de la télé.

    `faults` programme des refus : {"Play": [705, 705]} refuse les deux premiers
    Play avec l'erreur UPnP 705. `settle_delay` garde la télé en STOPPED un moment
    après Play, comme une télé qui affiche sa demande d'autorisation. `delays`
    ralentit la réponse à une action. `busy_elsewhere` : la télé accepte tout mais
    reste en lecture d'un autre contenu, sans jamais venir chercher notre flux.
    `leaves_after` : après ce nombre d'octets lus, elle lâche notre flux tout en se
    disant toujours en lecture (un autre appareil a pris la main).
    """

    def __init__(self, *, authorizes=True, faults=None, initial_state="NO_MEDIA_PRESENT", settle_delay=0.0,
                 delays=None, busy_elsewhere=False, leaves_after=None):
        self.actions = []
        self.uri = None
        self.state = initial_state
        self.bytes_read = 0
        self.authorizes = authorizes
        self.faults = {action: list(codes) for action, codes in (faults or {}).items()}
        self.settle_delay = settle_delay
        self.delays = delays or {}
        self.busy_elsewhere = busy_elsewhere
        self.leaves_after = leaves_after
        if busy_elsewhere:
            self.state = "PLAYING"
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, payload):
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                action = self.headers["SOAPACTION"].strip('"').split("#")[1]
                fake.actions.append(action)
                time.sleep(fake.delays.get(action, 0))
                if fake.faults.get(action):
                    code = fake.faults[action].pop(0)
                    reason = "Transport is locked" if code == 705 else f"Refus {code}"
                    self._send(500, ("<s:Envelope><s:Body><s:Fault><detail><UPnPError>"
                                     f"<errorCode>{code}</errorCode><errorDescription>{reason}"
                                     "</errorDescription></UPnPError></detail></s:Fault></s:Body></s:Envelope>").encode())
                    return
                answer = ""
                if fake.busy_elsewhere and action != "GetTransportInfo":
                    pass
                elif action == "SetAVTransportURI":
                    fake.uri = re.search(r"<CurrentURI>([^<]*)", body).group(1)
                    fake.state = "STOPPED"
                elif action == "Play":
                    if not fake.authorizes:
                        fake.state = "TRANSITIONING"
                    else:
                        if fake.settle_delay == 0:
                            fake.state = "TRANSITIONING"
                        threading.Thread(target=fake._begin, args=(fake.actions.count("Stop"),),
                                         daemon=True).start()
                elif action == "Stop":
                    fake.state = "STOPPED"
                elif action == "GetTransportInfo":
                    answer = f"<CurrentTransportState>{fake.state}</CurrentTransportState>"
                self._send(200, f"<s:Envelope><s:Body>{answer}</s:Body></s:Envelope>".encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _begin(self, stops_before):
        time.sleep(self.settle_delay)
        if self.actions.count("Stop") != stops_before:  # arrêtée pendant qu'elle attendait
            return
        self.state = "TRANSITIONING"
        try:
            with urllib.request.urlopen(self.uri, timeout=5) as stream:
                while self.state in ("TRANSITIONING", "PLAYING", "PAUSED_PLAYBACK"):
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    self.bytes_read += len(chunk)
                    if self.bytes_read >= 20000 and self.state == "TRANSITIONING":
                        self.state = "PLAYING"
                    if self.leaves_after is not None and self.bytes_read >= self.leaves_after:
                        break
        except OSError:
            pass

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class CastHarness:
    """Lance un Cast dans un fil et expose sa raison de fin."""

    def __init__(self, fake, capture=FAKE_CAPTURE, play_timeout=5.0, control_port=None):
        self.port = free_port()
        self.stop = threading.Event()
        self.result = None
        self.error = None
        self.playing_signals = 0
        renderer = Renderer("127.0.0.1", control_port or fake.port)
        self.cast = Cast(renderer, capture, "127.0.0.1", self.port, "127.0.0.1",
                         play_timeout=play_timeout, poll=0.05, on_playing=self._count_playing)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _count_playing(self):
        self.playing_signals += 1

    def _run(self):
        try:
            self.result = self.cast.run(self.stop)
        except Exception as error:  # la raison de l'échec est l'objet du test
            self.error = error

    def join(self, timeout=10):
        self.thread.join(timeout)
        return not self.thread.is_alive()


class ChooseMonitorTest(unittest.TestCase):
    MONITORS = [Monitor("DP-2", focused=False), Monitor("DP-3", focused=True)]

    def test_ac_tv_01_defaults_to_focused_monitor(self):
        self.assertEqual(tv_cast.choose_monitor(None, self.MONITORS), "DP-3")

    def test_ac_tv_01_uses_requested_monitor(self):
        self.assertEqual(tv_cast.choose_monitor("DP-2", self.MONITORS), "DP-2")

    def test_ac_tv_01_rejects_unknown_monitor(self):
        with self.assertRaisesRegex(ValueError, "HDMI-9.*DP-2.*DP-3"):
            tv_cast.choose_monitor("HDMI-9", self.MONITORS)

    def test_ac_tv_01_rejects_empty_monitor_list(self):
        with self.assertRaises(ValueError):
            tv_cast.choose_monitor(None, [])


class CaptureCommandTest(unittest.TestCase):
    def test_ac_tv_01_captures_requested_monitor_with_sound_to_stdout(self):
        command = tv_cast.capture_command("DP-2")
        self.assertEqual(command[command.index("-w") + 1], "DP-2")
        self.assertEqual(command[command.index("-c") + 1], "mpegts")
        self.assertEqual(command[command.index("-a") + 1], "default_output")
        self.assertEqual(command[command.index("-ac") + 1], "aac")

    def test_ac_tv_15_captures_sixty_constant_frames_per_second_at_25_megabits(self):
        command = tv_cast.capture_command("DP-2")
        self.assertEqual(command[command.index("-f") + 1], "60")
        self.assertEqual(command[command.index("-fm") + 1], "cfr")
        self.assertEqual(command[command.index("-bm") + 1], "cbr")
        self.assertEqual(command[command.index("-q") + 1], "25000")
        # Une image complète par seconde : la télé accroche le flux sans attendre.
        self.assertEqual(command[command.index("-keyint") + 1], "1")

    def test_ac_tv_01_never_writes_the_screen_to_a_file(self):
        command = tv_cast.capture_command("DP-2")
        for option in ("-o", "-ro", "-r", "-replay-storage", "-sc"):
            self.assertNotIn(option, command)


class ProtocolTest(unittest.TestCase):
    def test_parses_transport_state(self):
        xml = "<u:R><CurrentTransportState>PLAYING</CurrentTransportState></u:R>"
        self.assertEqual(tv_cast.parse_transport_state(xml), "PLAYING")

    def test_rejects_answer_without_transport_state(self):
        with self.assertRaises(tv_cast.ProtocolError):
            tv_cast.parse_transport_state("<html>404</html>")

    def test_ac_tv_13_reads_the_reason_of_a_refusal(self):
        fault = ("<s:Fault><detail><UPnPError xmlns=\"urn:schemas-upnp-org:control-1-0\"><errorCode>705</errorCode>"
                 "<errorDescription>Transport is locked</errorDescription></UPnPError></detail></s:Fault>")
        self.assertEqual(tv_cast.parse_upnp_error(fault), (705, "Transport is locked"))

    def test_ac_tv_13_an_answer_without_upnp_error_has_no_reason(self):
        self.assertIsNone(tv_cast.parse_upnp_error("<html>500</html>"))
        self.assertIsNone(tv_cast.parse_upnp_error(""))

    def test_ac_tv_04_television_name_is_resolved_to_its_address(self):
        self.assertEqual(tv_cast.resolve_address("localhost"), "127.0.0.1")
        self.assertEqual(tv_cast.resolve_address("127.0.0.1"), "127.0.0.1")

    def test_ac_tv_04_unknown_television_name_is_a_configuration_error(self):
        with self.assertRaises(tv_cast.ConfigError):
            tv_cast.resolve_address("tele-qui-n-existe-pas.invalid")

    def test_soap_body_escapes_arguments(self):
        body = tv_cast.soap_body("SetAVTransportURI", {"CurrentURI": "http://a/b?x=1&y=<2>"}).decode()
        self.assertIn("<CurrentURI>http://a/b?x=1&amp;y=&lt;2&gt;</CurrentURI>", body)
        self.assertIn("<InstanceID>0</InstanceID>", body)
        self.assertNotIn("y=<2>", body)

    def test_metadata_declares_an_mpeg_ts_video_at_the_stream_url(self):
        didl = tv_cast.didl_metadata("http://pc.example:8790/jeton/ecran.ts")
        self.assertIn("http-get:*:video/mpeg:", didl)
        self.assertIn(">http://pc.example:8790/jeton/ecran.ts</res>", didl)


class HubTest(unittest.TestCase):
    def test_subscriber_receives_chunks_in_order(self):
        hub = Hub()
        subscription = hub.subscribe()
        for chunk in (b"a", b"b", b"c"):
            hub.publish(chunk)
        self.assertEqual([subscription.get(timeout=1) for _ in range(3)], [b"a", b"b", b"c"])

    def test_slow_subscriber_is_dropped_and_never_blocks_the_capture(self):
        hub = Hub(capacity=2)
        hub.subscribe()  # ne lit jamais
        started = time.monotonic()
        for _ in range(50):
            hub.publish(b"x")
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(hub.subscriber_count, 0)

    def test_unsubscribed_reader_receives_nothing_more(self):
        hub = Hub()
        subscription = hub.subscribe()
        hub.unsubscribe(subscription)
        hub.publish(b"x")
        self.assertTrue(subscription.empty())


class ReaderCountTest(unittest.TestCase):
    """Un lecteur, c'est une connexion ouverte : même en retard, la télé est encore là."""

    def test_ac_tv_06_a_reader_too_slow_to_follow_is_still_a_reader_until_it_hangs_up(self):
        hub = Hub(capacity=2)
        subscription = hub.subscribe()
        for _ in range(5):
            hub.publish(b"x")  # la file déborde : ce lecteur ne reçoit plus les blocs suivants
        self.assertEqual(hub.reader_count, 1)
        hub.unsubscribe(subscription)
        self.assertEqual(hub.reader_count, 0)
        hub.unsubscribe(subscription)  # raccrocher deux fois ne libère pas deux places
        self.assertEqual(hub.reader_count, 0)

    def test_ac_tv_04_a_slow_reader_keeps_its_place_until_it_hangs_up(self):
        hub = Hub(capacity=2, max_readers=1)
        subscription = hub.subscribe()
        for _ in range(5):
            hub.publish(b"x")
        self.assertIsNone(hub.subscribe())
        hub.unsubscribe(subscription)
        self.assertIsNotNone(hub.subscribe())

    def test_ac_tv_06_without_reader_nobody_is_counted(self):
        self.assertEqual(Hub().reader_count, 0)


class StreamServerTest(unittest.TestCase):
    PATH = "/jeton-de-test/ecran.ts"

    def setUp(self):
        self.hub = Hub()
        self.port = free_port()
        self.server = tv_cast.make_stream_server("127.0.0.1", self.port, self.hub, "127.0.0.1", self.PATH,
                                                 request_timeout=0.4)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.feeding = True
        threading.Thread(target=self._feed, daemon=True).start()

    def _feed(self):
        while self.feeding:
            self.hub.publish(b"G" * 1880)
            time.sleep(0.005)

    def tearDown(self):
        self.feeding = False
        self.hub.close()
        self.server.shutdown()
        self.server.server_close()

    def _request(self, method, path, source="127.0.0.1"):
        """Envoie une requête ; rend (en-tête, corps), vides si le serveur ferme sans répondre."""
        data = b""
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=3, source_address=(source, 0)) as s:
                s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
                while len(data) < 6000:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    data += chunk
        except (ConnectionError, socket.timeout):
            pass
        head, _, body = data.partition(b"\r\n\r\n")
        return head.decode(), body

    def _seconds_until_closed(self, source):
        """Ouvre une connexion muette et mesure quand le serveur la ferme (None s'il la garde)."""
        started = time.monotonic()
        with socket.create_connection(("127.0.0.1", self.port), timeout=3, source_address=(source, 0)) as s:
            try:
                return time.monotonic() - started if s.recv(1) == b"" else None
            except ConnectionError:
                return time.monotonic() - started
            except socket.timeout:
                return None

    def test_ac_tv_04_television_receives_the_stream_with_dlna_headers(self):
        head, body = self._request("GET", self.PATH)
        self.assertTrue(head.startswith("HTTP/1.1 200"))
        self.assertIn("Content-Type: video/mpeg", head)
        self.assertIn("transferMode.dlna.org: Streaming", head)
        self.assertIn("contentFeatures.dlna.org: ", head)
        self.assertGreater(len(body), 1880)
        self.assertEqual(set(body), {ord("G")})

    def test_ac_tv_04_other_device_receives_nothing_at_all(self):
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                head, body = self._request(method, self.PATH, source="127.0.0.2")
                self.assertEqual((head, body), ("", b""))

    def test_ac_tv_04_silent_connections_from_other_devices_are_closed_at_once(self):
        delays = [self._seconds_until_closed("127.0.0.2") for _ in range(20)]
        self.assertNotIn(None, delays)
        self.assertLess(max(delays), 0.3)

    def test_ac_tv_04_a_silent_connection_from_the_television_does_not_stay_open_forever(self):
        delay = self._seconds_until_closed("127.0.0.1")
        self.assertIsNotNone(delay)
        self.assertGreater(delay, 0.2)  # le délai de lecture, pas un refus immédiat

    def test_ac_tv_04_stream_is_only_at_the_announced_path(self):
        for path in ("/ecran.ts", "/", "/autre/ecran.ts", self.PATH + "/"):
            with self.subTest(path=path):
                head, body = self._request("GET", path)
                self.assertTrue(head.startswith("HTTP/1.1 404"))
                self.assertNotIn(b"G" * 188, body)

    def test_ac_tv_04_the_number_of_simultaneous_readers_is_bounded(self):
        readers = []
        self.addCleanup(lambda: [reader.close() for reader in readers])
        for _ in range(tv_cast.MAX_READERS):
            reader = socket.create_connection(("127.0.0.1", self.port), timeout=3)
            reader.sendall(f"GET {self.PATH} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            self.assertTrue(reader.recv(12).startswith(b"HTTP/1.1 200"))
            readers.append(reader)
        head, body = self._request("GET", self.PATH)
        self.assertTrue(head.startswith("HTTP/1.1 503"))
        self.assertNotIn(b"G" * 188, body)
        readers.pop().close()  # une place libérée se reprend
        self.assertTrue(wait_until(lambda: self._request("GET", self.PATH)[0].startswith("HTTP/1.1 200")))

    def test_head_announces_the_stream_without_sending_it(self):
        head, body = self._request("HEAD", self.PATH)
        self.assertTrue(head.startswith("HTTP/1.1 200"))
        self.assertEqual(body, b"")


class CastTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRenderer()
        self.addCleanup(self.fake.close)

    def test_ac_tv_01_television_is_told_to_play_the_stream_and_plays_it(self):
        harness = CastHarness(self.fake)
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        self.assertEqual(self.fake.actions[:2], ["SetAVTransportURI", "Play"])
        self.assertTrue(self.fake.uri.startswith(f"http://127.0.0.1:{harness.port}/"))
        self.assertTrue(self.fake.uri.endswith("/" + tv_cast.STREAM_NAME))
        self.assertGreaterEqual(self.fake.bytes_read, 20000)

    def test_ac_tv_04_each_cast_announces_an_unpredictable_stream_address(self):
        paths = set()
        for _ in range(2):
            fake = FakeRenderer()
            self.addCleanup(fake.close)
            harness = CastHarness(fake)
            self.assertTrue(wait_until(lambda: fake.state == "PLAYING"))
            token = fake.uri.split("/")[3]
            self.assertGreaterEqual(len(token), 20)
            paths.add(fake.uri.split("/", 3)[3])
            harness.stop.set()
            self.assertTrue(harness.join())
        self.assertEqual(len(paths), 2)

    def test_ac_tv_01_playing_is_signalled_once_when_the_television_plays(self):
        harness = CastHarness(self.fake)
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        self.assertTrue(wait_until(lambda: harness.playing_signals == 1))
        time.sleep(0.3)
        self.assertEqual(harness.playing_signals, 1)

    def test_ac_tv_02_stop_ends_playback_capture_and_server(self):
        harness = CastHarness(self.fake)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        harness.stop.set()
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.STOP_REQUESTED)
        self.assertEqual(self.fake.actions[-1], "Stop")
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))

    def test_ac_tv_02_nothing_is_stopped_before_stop_is_requested(self):
        harness = CastHarness(self.fake)
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        time.sleep(0.3)
        self.assertNotIn("Stop", self.fake.actions)
        self.assertIsNone(harness.cast.capture.poll())
        self.assertTrue(port_is_open(harness.port))

    def test_ac_tv_06_ends_when_television_stops_playback(self):
        harness = CastHarness(self.fake)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        time.sleep(0.2)
        self.fake.state = "STOPPED"  # l'utilisateur quitte la lecture à la télécommande
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.RENDERER_STOPPED)
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))

    def test_ac_tv_06_ends_and_stops_television_when_capture_dies(self):
        harness = CastHarness(self.fake, capture=SHORT_CAPTURE)
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.CAPTURE_ENDED)
        self.assertEqual(self.fake.actions[-1], "Stop")
        self.assertFalse(port_is_open(harness.port))

    def test_ac_tv_06_ends_when_the_television_becomes_unreachable(self):
        harness = CastHarness(self.fake)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        time.sleep(0.2)
        self.fake.close()  # la télé est débranchée
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.RENDERER_LOST)
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))

    def test_ac_tv_06_stopped_before_any_playback_does_not_end_the_cast(self):
        waiting = FakeRenderer(settle_delay=0.5)  # STOPPED tant que l'autorisation n'est pas donnée
        self.addCleanup(waiting.close)
        harness = CastHarness(waiting)
        self.addCleanup(harness.stop.set)
        time.sleep(0.3)
        self.assertEqual(waiting.state, "STOPPED")
        self.assertTrue(harness.thread.is_alive())
        self.assertEqual(harness.playing_signals, 0)
        self.assertTrue(wait_until(lambda: waiting.state == "PLAYING"))
        self.assertTrue(harness.thread.is_alive())

    def test_ac_tv_06_pause_on_television_does_not_end_the_cast(self):
        harness = CastHarness(self.fake)
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: self.fake.state == "PLAYING"))
        self.fake.state = "PAUSED_PLAYBACK"
        time.sleep(0.4)
        self.assertIsNone(harness.result)
        self.assertNotIn("Stop", self.fake.actions)
        self.assertIsNone(harness.cast.capture.poll())
        self.assertTrue(port_is_open(harness.port))

    def test_ac_tv_06_ends_without_stopping_the_television_when_it_left_for_other_content(self):
        taken = FakeRenderer(leaves_after=600000)  # un autre appareil prend la main sur la télé
        self.addCleanup(taken.close)
        harness = CastHarness(taken)
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.RENDERER_LEFT)
        self.assertEqual(taken.state, "PLAYING")
        self.assertNotIn("Stop", taken.actions)  # ce qu'elle lit maintenant n'est pas à nous
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))

    def test_ac_tv_05_playback_of_other_content_is_not_taken_for_ours(self):
        elsewhere = FakeRenderer(busy_elsewhere=True)
        self.addCleanup(elsewhere.close)
        harness = CastHarness(elsewhere, play_timeout=0.6)
        self.assertTrue(harness.join())
        self.assertEqual(harness.playing_signals, 0)
        self.assertEqual(harness.result, End.NEVER_PLAYED)
        self.assertEqual(elsewhere.bytes_read, 0)

    def test_ac_tv_02_a_stop_asked_while_announcing_the_stream_cancels_the_play_order(self):
        slow = FakeRenderer(delays={"SetAVTransportURI": 0.5})
        self.addCleanup(slow.close)
        harness = CastHarness(slow)
        self.assertTrue(wait_until(lambda: "SetAVTransportURI" in slow.actions))
        harness.stop.set()
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.STOP_REQUESTED)
        self.assertNotIn("Play", slow.actions)
        self.assertEqual(slow.actions[-1], "Stop")

    def test_ac_tv_13_play_is_asked_again_while_television_is_locked(self):
        locked = FakeRenderer(faults={"Play": [705, 705]})  # la télé examine encore le flux
        self.addCleanup(locked.close)
        harness = CastHarness(locked)
        harness.cast.lock_delay = 0.01
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: locked.state == "PLAYING"))
        self.assertEqual(locked.actions.count("Play"), 3)
        self.assertIsNone(harness.error)

    def test_ac_tv_13_a_television_that_stays_locked_is_an_error_after_bounded_attempts(self):
        locked = FakeRenderer(faults={"Play": [705] * 1000})
        self.addCleanup(locked.close)
        harness = CastHarness(locked)
        harness.cast.lock_delay = 0.01
        self.assertTrue(harness.join())
        self.assertIsInstance(harness.error, tv_cast.RendererError)
        self.assertEqual(harness.error.code, 705)
        self.assertIn("Transport is locked", str(harness.error))
        self.assertEqual(locked.actions.count("Play"), harness.cast.lock_attempts)
        self.assertEqual(locked.actions[-1], "Stop")
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))
        self.assertEqual(harness.playing_signals, 0)

    def test_ac_tv_13_announcing_the_stream_is_asked_again_while_television_is_busy(self):
        busy = FakeRenderer(faults={"SetAVTransportURI": [701, 705]})
        self.addCleanup(busy.close)
        harness = CastHarness(busy)
        harness.cast.lock_delay = 0.01
        self.addCleanup(harness.stop.set)
        self.assertTrue(wait_until(lambda: busy.state == "PLAYING"))
        self.assertEqual(busy.actions.count("SetAVTransportURI"), 3)

    def test_ac_tv_13_a_definitive_refusal_is_reported_at_once(self):
        refusing = FakeRenderer(faults={"Play": [714] * 1000})
        self.addCleanup(refusing.close)
        harness = CastHarness(refusing)
        harness.cast.lock_delay = 0.01
        self.assertTrue(harness.join())
        self.assertIsInstance(harness.error, tv_cast.RendererError)
        self.assertEqual(harness.error.code, 714)
        self.assertEqual(refusing.actions.count("Play"), 1)

    def test_ac_tv_05_television_is_not_stopped_when_it_never_accepted_the_stream(self):
        refusing = FakeRenderer(initial_state="PLAYING", faults={"SetAVTransportURI": [714]})
        self.addCleanup(refusing.close)
        harness = CastHarness(refusing)
        self.assertTrue(harness.join())
        self.assertIsInstance(harness.error, tv_cast.RendererError)
        self.assertNotIn("Stop", refusing.actions)  # ce que la télé lisait n'est pas à nous
        self.assertNotIn("Play", refusing.actions)
        self.assertEqual(refusing.state, "PLAYING")
        self.assertEqual(harness.playing_signals, 0)
        self.assertIsNotNone(harness.cast.capture.poll())

    def test_ac_tv_02_stop_is_obeyed_while_the_television_stays_locked(self):
        locked = FakeRenderer(faults={"Play": [705] * 1000})
        self.addCleanup(locked.close)
        harness = CastHarness(locked)
        harness.cast.lock_delay = 30  # sans arrêt, la diffusion insisterait plusieurs minutes
        self.assertTrue(wait_until(lambda: "Play" in locked.actions))
        harness.stop.set()
        self.assertTrue(harness.join(timeout=3))
        self.assertEqual(harness.result, End.STOP_REQUESTED)
        self.assertEqual(locked.actions[-1], "Stop")
        self.assertIsNotNone(harness.cast.capture.poll())

    def test_ac_tv_02_stop_is_obeyed_while_the_capture_has_produced_nothing(self):
        harness = CastHarness(self.fake, capture=SILENT_CAPTURE)
        harness.cast.first_data_timeout = 30
        time.sleep(0.3)
        harness.stop.set()
        self.assertTrue(harness.join(timeout=3))
        self.assertEqual(harness.result, End.STOP_REQUESTED)
        self.assertEqual(self.fake.actions, [])
        self.assertIsNotNone(harness.cast.capture.poll())

    def test_ac_tv_05_a_capture_that_dies_at_once_is_reported_without_waiting(self):
        harness = CastHarness(self.fake, capture=[sys.executable, "-c", "raise SystemExit(3)"])
        harness.cast.first_data_timeout = 30
        self.assertTrue(harness.join(timeout=3))
        self.assertEqual(harness.result, End.CAPTURE_ENDED)
        self.assertEqual(self.fake.actions, [])

    def test_ac_tv_05_gives_up_when_television_never_plays(self):
        refusing = FakeRenderer(authorizes=False)  # demande d'autorisation jamais acceptée
        self.addCleanup(refusing.close)
        harness = CastHarness(refusing, play_timeout=0.4)
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.NEVER_PLAYED)
        self.assertEqual(refusing.actions[-1], "Stop")
        self.assertIsNotNone(harness.cast.capture.poll())

    def test_ac_tv_05_unreachable_television_is_an_error_and_leaves_nothing_running(self):
        harness = CastHarness(self.fake, control_port=free_port())
        self.assertTrue(harness.join())
        self.assertIsInstance(harness.error, OSError)
        self.assertIsNotNone(harness.cast.capture.poll())
        self.assertFalse(port_is_open(harness.port))
        self.assertEqual(harness.playing_signals, 0)

    def test_ac_tv_05_capture_that_produces_nothing_is_reported_without_bothering_the_television(self):
        harness = CastHarness(self.fake, capture=SILENT_CAPTURE)
        harness.cast.first_data_timeout = 0.3
        self.assertTrue(harness.join())
        self.assertEqual(harness.result, End.CAPTURE_ENDED)
        self.assertNotIn("Play", self.fake.actions)
        self.assertIsNotNone(harness.cast.capture.poll())


class PidFileTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.pidfile = os.path.join(self.directory.name, "tv-cast.pid")

    def _spawn(self, *arguments):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", *arguments])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_ac_tv_05_running_cast_is_recognised(self):
        process = self._spawn("_serve", "DP-3")
        with open(self.pidfile, "w") as f:
            f.write(str(process.pid))
        self.assertEqual(tv_cast.read_live_pid(self.pidfile, marker="_serve"), process.pid)

    def test_ac_tv_02_a_program_that_merely_mentions_the_marker_is_never_targeted(self):
        # « npm run _serve », ou tout programme dont un argument vaut par hasard le marqueur.
        for arguments in (("_serve",), ("_serve", "DP-3", "autre"), ("run", "_serve", "--", "x", "y")):
            with self.subTest(arguments=arguments):
                process = self._spawn(*arguments)
                with open(self.pidfile, "w") as f:
                    f.write(str(process.pid))
                self.assertIsNone(tv_cast.read_live_pid(self.pidfile, marker="_serve"))

    def test_ac_tv_02_stale_pid_of_another_program_is_never_taken_for_a_cast(self):
        process = self._spawn("autre-chose")
        with open(self.pidfile, "w") as f:
            f.write(str(process.pid))
        self.assertIsNone(tv_cast.read_live_pid(self.pidfile, marker="_serve"))

    def test_missing_or_garbage_pidfile_means_no_cast(self):
        self.assertIsNone(tv_cast.read_live_pid(self.pidfile, marker="_serve"))
        with open(self.pidfile, "w") as f:
            f.write("pas un nombre")
        self.assertIsNone(tv_cast.read_live_pid(self.pidfile, marker="_serve"))


class CastMonitorTest(PidFileTest):
    def test_ac_tv_08_names_the_monitor_being_cast(self):
        process = self._spawn("_serve", "DP-3")
        with open(self.pidfile, "w") as f:
            f.write(str(process.pid))
        self.assertEqual(tv_cast.read_cast_monitor(self.pidfile, marker="_serve"), "DP-3")

    def test_ac_tv_08_another_program_is_not_a_cast(self):
        process = self._spawn("autre-chose", "DP-3")
        with open(self.pidfile, "w") as f:
            f.write(str(process.pid))
        self.assertIsNone(tv_cast.read_cast_monitor(self.pidfile, marker="_serve"))

    def test_ac_tv_08_a_cast_is_starting_until_the_television_plays(self):
        process = self._spawn("_serve", "DP-3")
        with open(self.pidfile, "w") as f:
            f.write(f"{process.pid}\n")
        self.assertFalse(tv_cast.read_live_cast(self.pidfile, marker="_serve").playing)
        with open(self.pidfile, "a") as f:
            f.write("playing\n")
        self.assertTrue(tv_cast.read_live_cast(self.pidfile, marker="_serve").playing)

    def test_ac_tv_08_state_is_json_for_the_bar(self):
        self.assertEqual(json.loads(tv_cast.state_json(configured=True, monitor="DP-3", playing=True)),
                         {"configured": True, "monitor": "DP-3", "playing": True})
        self.assertEqual(json.loads(tv_cast.state_json(configured=False, monitor=None, playing=False)),
                         {"configured": False, "monitor": None, "playing": False})

    def test_ac_tv_05_only_one_cast_can_hold_the_pidfile(self):
        first = tv_cast.claim_pidfile(self.pidfile)
        self.addCleanup(first.close)
        self.assertIsNotNone(first)
        self.assertIsNone(tv_cast.claim_pidfile(self.pidfile))
        with open(self.pidfile) as f:
            self.assertEqual(f.read().split()[0], str(os.getpid()))

    def test_ac_tv_05_a_pidfile_left_by_a_dead_cast_can_be_claimed_again(self):
        with open(self.pidfile, "w") as f:
            f.write("999999\nplaying\n")
        claim = tv_cast.claim_pidfile(self.pidfile)
        self.addCleanup(claim.close)
        self.assertIsNotNone(claim)
        with open(self.pidfile) as f:
            self.assertEqual(f.read().split(), [str(os.getpid())])


class ForcedStopTest(unittest.TestCase):
    """Un processus de diffusion qui n'obéit plus : `stop` finit par le tuer."""

    DEAF = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('prêt', flush=True); time.sleep(60)"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.pidfile = os.path.join(directory.name, "tv-cast.pid")
        self.process = subprocess.Popen([sys.executable, "-c", self.DEAF, "_serve", "DP-3"],
                                        stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(self.process.stdout.close)
        self.addCleanup(self.process.wait)
        self.addCleanup(self.process.kill)
        self.process.stdout.readline()  # il ignore désormais SIGTERM
        self.fake = FakeRenderer()
        self.addCleanup(self.fake.close)
        for name, value in (("PIDFILE", self.pidfile), ("STOP_GRACE", 0.4),
                            ("load_config", lambda: tv_cast.Config("127.0.0.1", self.fake.port))):
            patcher = unittest.mock.patch.object(tv_cast, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _stop(self, lines):
        with open(self.pidfile, "w") as f:
            f.write("".join(f"{line}\n" for line in lines))
        with open(os.devnull, "w") as quiet, unittest.mock.patch("sys.stdout", quiet), \
                unittest.mock.patch("sys.stderr", quiet):
            return tv_cast.stop()

    def test_ac_tv_02_a_cast_that_ignores_the_request_is_killed_and_the_television_told_to_stop(self):
        self.assertEqual(self._stop([self.process.pid, "playing"]), 1)
        self.assertEqual(self.process.wait(timeout=3), -signal.SIGKILL)
        self.assertEqual(self.fake.actions, ["Stop"])

    def test_ac_tv_05_killing_a_cast_the_television_never_played_leaves_the_television_alone(self):
        self.assertEqual(self._stop([self.process.pid]), 1)
        self.assertEqual(self.process.wait(timeout=3), -signal.SIGKILL)
        self.assertEqual(self.fake.actions, [])


class TogglePlanTest(unittest.TestCase):
    def test_ac_tv_07_starts_when_nothing_is_cast(self):
        self.assertEqual(tv_cast.toggle_plan(None, "DP-3"), ["start"])

    def test_ac_tv_07_stops_when_the_same_monitor_is_cast(self):
        self.assertEqual(tv_cast.toggle_plan("DP-3", "DP-3"), ["stop"])

    def test_ac_tv_07_switches_when_another_monitor_is_cast(self):
        self.assertEqual(tv_cast.toggle_plan("DP-2", "DP-3"), ["stop", "start"])


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "config.json")

    def test_ac_tv_09_television_address_comes_from_the_local_config(self):
        with open(self.path, "w") as f:
            json.dump({"tv_host": "tele.example"}, f)
        config = tv_cast.load_config(self.path)
        self.assertEqual(config.tv_host, "tele.example")
        self.assertEqual(config.stream_port, tv_cast.DEFAULT_STREAM_PORT)

    def test_ac_tv_09_missing_config_is_reported_not_guessed(self):
        with self.assertRaisesRegex(tv_cast.ConfigError, "tv_host"):
            tv_cast.load_config(self.path)

    def test_ac_tv_09_config_without_address_or_unreadable_is_rejected(self):
        for content in ('{"control_port": 9197}', "pas du json", '{"tv_host": ""}', "[]"):
            with open(self.path, "w") as f:
                f.write(content)
            with self.subTest(content=content), self.assertRaises(tv_cast.ConfigError):
                tv_cast.load_config(self.path)

    PRIVATE = re.compile(
        r"(?<![\d.])(?:192\.168|169\.254|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))"
        r"\.\d{1,3}\.\d{1,3}(?![\d.])"          # IPv4 privée, lien local, CGNAT
        r"|\bf[cd][0-9a-f]{2}:[0-9a-f:]+|\bfe80:[0-9a-f:]*"   # IPv6 locale
        r"|\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}\b"             # adresse MAC
        r"|\buuid:[0-9a-f-]{8,}",                               # identifiant d'appareil UPnP
        re.IGNORECASE)

    def test_ac_tv_09_no_private_network_address_in_versioned_sources(self):
        sources = [SCRIPT, Path(__file__), ROOT / "Readme.md", PLUGIN / "Displays.qml",
                   PLUGIN / "DisplayCastModel.js", PLUGIN / "tests" / "DisplayCastModel.test.js"]
        for source in sources:
            with self.subTest(source=source.name):
                self.assertEqual(self.PRIVATE.findall(source.read_text()), [])

    def test_ac_tv_09_the_guard_recognises_what_it_must_catch(self):
        # Valeurs fabriquées, coupées en deux pour que ce fichier ne se détecte pas lui-même.
        leaks = ["192.168" + ".250.250", "10" + ".250.250.250", "172.16" + ".250.250", "169.254" + ".250.250",
                 "100.64" + ".250.250", "http://192.168" + ".250.251:8790/x", "ip_192.168" + ".250.252",
                 "fd00:" + "5e00:5300::1", "fe" + "80::5e00:5301", "00:00:" + "5e:00:53:01",
                 "uuid:" + "00000000-0000-1000"]
        for leak in leaks:
            with self.subTest(leak=leak):
                self.assertTrue(self.PRIVATE.search(leak))
        for harmless in ["127.0.0.1", "8.8.8.8", "version 10.2", "239.255.255.250", "pc.example", "23:38:13"]:
            with self.subTest(harmless=harmless):
                self.assertIsNone(self.PRIVATE.search(harmless))


class StatusTest(unittest.TestCase):
    def test_ac_tv_03_reports_running_cast_with_television_state(self):
        text = tv_cast.describe_status(pid=4242, state="PLAYING")
        self.assertIn("en cours", text)
        self.assertIn("PLAYING", text)

    def test_ac_tv_03_reports_absence_of_cast(self):
        text = tv_cast.describe_status(pid=None, state="NO_MEDIA_PRESENT")
        self.assertIn("Aucune diffusion", text)
        self.assertNotIn("en cours", text)

    def test_ac_tv_03_reports_unreachable_television(self):
        self.assertIn("injoignable", tv_cast.describe_status(pid=None, state=None))


class CommandLineTest(unittest.TestCase):
    """La vraie commande, lancée comme le fait l'utilisateur ou la barre."""

    MONITORS = [{"name": "DP-2", "focused": True}, {"name": "DP-3", "focused": False}]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ("bin", "config/tv-cast", "run"):
            (self.root / name).mkdir(parents=True)
        self.monitors = self.root / "monitors.json"
        self.monitors.write_text(json.dumps(self.MONITORS))
        self.captures = self.root / "captures"
        self._executable("hyprctl", f"import sys\nsys.stdout.write(open({str(self.monitors)!r}).read())\n")
        self._executable("gpu-screen-recorder",
                         "import os, sys, time\n"
                         f"open({str(self.captures)!r}, 'a').write(str(os.getpid()) + '\\n')\n"
                         "while True:\n"
                         "    sys.stdout.buffer.write(b'G' * 188 * 64)\n"
                         "    sys.stdout.buffer.flush()\n"
                         "    time.sleep(0.01)\n")
        self.env = {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "HOME": str(self.root),
                    "XDG_CONFIG_HOME": str(self.root / "config"), "XDG_RUNTIME_DIR": str(self.root / "run")}
        self.stream_port = free_port()
        self.fake = self._television()
        self.addCleanup(self._kill_leftovers)

    def _executable(self, name, body):
        path = self.root / "bin" / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)

    def _television(self, **options):
        fake = FakeRenderer(**options)
        self.addCleanup(fake.close)
        self._configure(fake.port)
        return fake

    def _configure(self, control_port, host="localhost"):
        # Un nom et non une adresse : la télé doit rester autorisée à lire le flux.
        (self.root / "config" / "tv-cast" / "config.json").write_text(json.dumps(
            {"tv_host": host, "control_port": control_port, "stream_port": self.stream_port}))

    def _kill_leftovers(self):
        self.cli("stop")
        for pid in self._capture_pids() + ([self._daemon_pid()] if self._daemon_pid() else []):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def cli(self, *arguments):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *arguments], env=self.env,
                              capture_output=True, text=True, timeout=60)

    def state(self):
        return json.loads(self.cli("state").stdout)

    def _capture_pids(self):
        return [int(pid) for pid in self.captures.read_text().split()] if self.captures.exists() else []

    def _daemon_pid(self):
        try:
            return int((self.root / "run" / "tv-cast.pid").read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def captures_running(self):
        running = []
        for pid in self._capture_pids():
            try:
                with open(f"/proc/{pid}/stat") as stat:
                    if stat.read().rsplit(")", 1)[1].split()[0] != "Z":
                        running.append(pid)
            except OSError:
                pass
        return running

    def test_ac_tv_01_start_casts_the_requested_monitor(self):
        result = self.cli("start", "DP-3")
        self.assertEqual(result.returncode, 0, result.stderr)
        orders = [action for action in self.fake.actions if action != "GetTransportInfo"]
        self.assertEqual(orders, ["SetAVTransportURI", "Play"])
        self.assertEqual(self.fake.state, "PLAYING")
        self.assertEqual(self.state(), {"configured": True, "monitor": "DP-3", "playing": True})
        self.assertEqual(len(self.captures_running()), 1)

    def test_ac_tv_01_start_defaults_to_the_focused_monitor(self):
        self.assertEqual(self.cli("start").returncode, 0)
        self.assertEqual(self.state()["monitor"], "DP-2")

    def test_ac_tv_01_start_refuses_an_unknown_monitor_and_starts_nothing(self):
        result = self.cli("start", "HDMI-9")
        self.assertEqual(result.returncode, 2)
        self.assertIn("HDMI-9", result.stderr)
        self.assertEqual(self.fake.actions.count("SetAVTransportURI"), 0)
        self.assertEqual(self.captures_running(), [])
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_02_stop_ends_television_playback_capture_and_server(self):
        self.assertEqual(self.cli("start", "DP-3").returncode, 0)
        self.assertTrue(port_is_open(self.stream_port))
        result = self.cli("stop")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.fake.actions[-1], "Stop")
        self.assertEqual(self.fake.state, "STOPPED")
        self.assertEqual(self.captures_running(), [])
        self.assertFalse(port_is_open(self.stream_port))
        self.assertEqual(self.state(), {"configured": True, "monitor": None, "playing": False})

    def test_ac_tv_02_stop_without_a_cast_changes_nothing(self):
        result = self.cli("stop")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Aucune diffusion", result.stdout)
        self.assertEqual(self.fake.actions, [])

    def test_ac_tv_02_stop_is_obeyed_while_the_television_waits_for_authorization(self):
        waiting = self._television(authorizes=False)
        starter = subprocess.Popen([sys.executable, "-B", str(SCRIPT), "start", "DP-3"], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(starter.communicate)
        self.assertTrue(wait_until(lambda: "Play" in waiting.actions, timeout=15))
        self.assertEqual(self.state(), {"configured": True, "monitor": "DP-3", "playing": False})
        began = time.monotonic()
        self.assertEqual(self.cli("stop").returncode, 0)
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(waiting.actions[-1], "Stop")
        self.assertEqual(self.captures_running(), [])
        self.assertEqual(starter.wait(timeout=10), 1)  # ce démarrage-là n'a pas abouti

    def _start_in_background(self, monitor):
        starter = subprocess.Popen([sys.executable, "-B", str(SCRIPT), "start", monitor], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(starter.communicate)
        return starter

    def test_ac_tv_02_a_start_interrupted_before_the_cast_exists_starts_nothing(self):
        slow = self._television(delays={"GetTransportInfo": 1.5})
        starter = self._start_in_background("DP-3")
        self.assertTrue(wait_until(lambda: "GetTransportInfo" in slow.actions, timeout=15))
        starter.terminate()  # ce que fait la barre quand on annule
        self.assertEqual(starter.wait(timeout=10), 1)
        time.sleep(2.5)  # largement le temps qu'une diffusion non annulée aurait mis à partir
        self.assertNotIn("SetAVTransportURI", slow.actions)
        self.assertNotIn("Play", slow.actions)
        self.assertEqual(self.captures_running(), [])
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_02_a_start_interrupted_while_the_television_waits_stops_the_cast(self):
        waiting = self._television(authorizes=False)
        starter = self._start_in_background("DP-3")
        self.assertTrue(wait_until(lambda: "Play" in waiting.actions, timeout=15))
        starter.terminate()
        self.assertEqual(starter.wait(timeout=10), 1)
        self.assertEqual(waiting.actions[-1], "Stop")
        self.assertEqual(self.captures_running(), [])
        self.assertFalse(port_is_open(self.stream_port))
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_03_status_tells_whether_a_cast_runs(self):
        idle = self.cli("status")
        self.assertEqual(idle.returncode, 3)
        self.assertIn("Aucune diffusion", idle.stdout)
        self.assertEqual(self.cli("start", "DP-3").returncode, 0)
        running = self.cli("status")
        self.assertEqual(running.returncode, 0)
        self.assertIn("PLAYING", running.stdout)

    def test_ac_tv_05_second_start_is_refused_and_leaves_the_first_cast_alone(self):
        self.assertEqual(self.cli("start", "DP-3").returncode, 0)
        second = self.cli("start", "DP-2")
        self.assertEqual(second.returncode, 1)
        self.assertIn("déjà en cours", second.stderr)
        self.assertEqual(self.fake.actions.count("Play"), 1)
        self.assertEqual(self.state()["monitor"], "DP-3")
        self.assertEqual(len(self.captures_running()), 1)

    def test_ac_tv_05_unreachable_television_is_reported_and_nothing_runs(self):
        self._configure(free_port())
        result = self.cli("start", "DP-3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("injoignable", result.stderr)
        self.assertEqual(self.captures_running(), [])
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_05_start_does_not_take_another_playback_for_its_own(self):
        busy = self._television(initial_state="PLAYING", faults={"SetAVTransportURI": [714]})
        result = self.cli("start", "DP-3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("714", result.stderr)
        self.assertNotIn("Stop", busy.actions)
        self.assertEqual(self.captures_running(), [])
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_05_a_cast_killed_without_warning_does_not_block_the_next_one(self):
        self.assertEqual(self.cli("start", "DP-3").returncode, 0)
        os.killpg(self._daemon_pid(), signal.SIGKILL)
        self.assertTrue(wait_until(lambda: self.state()["monitor"] is None))
        self.assertTrue(wait_until(lambda: not port_is_open(self.stream_port)))
        self.assertEqual(self.cli("start", "DP-2").returncode, 0)
        self.assertEqual(self.state(), {"configured": True, "monitor": "DP-2", "playing": True})

    def test_ac_tv_07_toggle_starts_switches_and_stops(self):
        self.assertEqual(self.cli("toggle", "DP-3").returncode, 0)
        self.assertEqual(self.state()["monitor"], "DP-3")
        self.assertEqual(self.cli("toggle", "DP-2").returncode, 0)
        self.assertEqual(self.state()["monitor"], "DP-2")
        self.assertEqual(self.fake.actions.count("Stop"), 1)
        self.assertEqual(len(self.captures_running()), 1)
        self.assertEqual(self.cli("toggle", "DP-2").returncode, 0)
        self.assertIsNone(self.state()["monitor"])
        self.assertEqual(self.captures_running(), [])

    def test_ac_tv_07_toggle_stops_the_cast_of_a_monitor_that_was_switched_off(self):
        self.assertEqual(self.cli("toggle", "DP-3").returncode, 0)
        self.monitors.write_text(json.dumps(self.MONITORS[:1]))  # DP-3 vient d'être éteint
        result = self.cli("toggle", "DP-3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.state()["monitor"])

    def test_ac_tv_07_toggle_refuses_an_unknown_monitor_and_keeps_the_running_cast(self):
        self.assertEqual(self.cli("toggle", "DP-3").returncode, 0)
        self.assertEqual(self.cli("toggle", "HDMI-9").returncode, 2)
        self.assertEqual(self.state()["monitor"], "DP-3")
        self.assertNotIn("Stop", self.fake.actions)

    def test_ac_tv_08_state_never_talks_to_the_television(self):
        self.assertEqual(self.cli("start", "DP-3").returncode, 0)
        asked = len(self.fake.actions)
        for _ in range(3):
            self.assertEqual(self.state()["monitor"], "DP-3")
        # Seul le processus de diffusion interroge la télé, une fois par seconde.
        self.assertLessEqual(len(self.fake.actions) - asked, 2)
        self.assertEqual(self.cli("stop").returncode, 0)
        asked = len(self.fake.actions)
        self.assertEqual(self.state(), {"configured": True, "monitor": None, "playing": False})
        self.assertEqual(len(self.fake.actions), asked)

    def test_ac_tv_08_state_does_not_need_the_television(self):
        self.fake.close()
        result = self.cli("state")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"configured": True, "monitor": None, "playing": False})

    def test_ac_tv_09_without_local_configuration_nothing_is_cast(self):
        (self.root / "config" / "tv-cast" / "config.json").unlink()
        self.assertEqual(self.state(), {"configured": False, "monitor": None, "playing": False})
        result = self.cli("start", "DP-3")
        self.assertEqual(result.returncode, 2)
        self.assertIn("tv_host", result.stderr)
        self.assertEqual(self.captures_running(), [])


if __name__ == "__main__":
    unittest.main()
