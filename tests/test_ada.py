import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ada import agent, backend, cli, config, history, i18n, music, player_daemon

os.environ["ADA_LANG"] = "en"


class MusicTests(unittest.TestCase):
    def test_help_strips_user_input_and_lists_usage(self):
        out = music.run_command(["help", "--userInput", "x"])
        self.assertTrue(out.startswith("exit=0\n"))
        self.assertIn("search song", out)
        self.assertIn("ada --login", out)

    def test_display_command_strips_optional_flags(self):
        self.assertEqual(
            music.display_command(["search", "song", "--keyword", "x", "--userInput", "hi", "--output", "json"]),
            ["ada-music", "search", "song", "--keyword", "x"],
        )

    def test_blocks_dangerous_commands(self):
        for cmd in ("login", "logout", "config", "cloudupload", "aisong"):
            out = music.run_command([cmd])
            self.assertTrue(out.startswith("exit=1\n"))

    def test_rejects_non_numeric_id(self):
        out = music.run_command(["play", "--song", "--original-id", "ABC"])
        self.assertIn("numeric IDs", out)

    def test_search_song_uses_backend_and_condenses(self):
        raw = {"songCount": 1, "songs": [{"id": 19292984, "name": "Love Story"}]}
        rows = [
            {
                "id": 19292984,
                "originalId": 19292984,
                "name": "Love Story",
                "artists": ["Taylor Swift"],
                "album": "Fearless",
                "duration": 236266,
                "playable": True,
                "vip": True,
            }
        ]
        with mock.patch.object(music.backend, "search_raw", return_value=raw) as search, mock.patch.object(
            music.backend, "rows", return_value=rows
        ):
            out = music.run_command(["search", "song", "--keyword", "Love Story", "--userInput", "播放"])
        search.assert_called_once_with("Love Story", 1, 30)
        data = json.loads(out.split("\n", 1)[1])
        self.assertEqual(data["recordCount"], 1)
        rec = data["records"][0]
        self.assertEqual(rec["originalId"], 19292984)
        self.assertEqual(rec["durationSec"], 236)
        self.assertTrue(rec["visible"])
        self.assertTrue(rec["vip"])

    def test_search_album_keeps_publish_date(self):
        raw = {
            "albumCount": 1,
            "albums": [
                {"id": 5, "name": "任天堂", "artist": {"name": "G.E.M.邓紫棋"}, "publishTime": 1795104000000}
            ],
        }
        with mock.patch.object(music.backend, "search_raw", return_value=raw):
            out = music.run_command(["search", "album", "--keyword", "邓紫棋"])
        rec = json.loads(out.split("\n", 1)[1])["records"][0]
        self.assertEqual(rec["id"], 5)
        self.assertEqual(rec["publishDate"], "2026-11-19")
        self.assertEqual(rec["artists"], ["G.E.M.邓紫棋"])

    def test_play_song_and_playlist_call_player(self):
        with mock.patch.object(music.player, "request", return_value={"success": True}) as req:
            music.run_command(["play", "--song", "--original-id", "123"])
            req.assert_called_once_with("play_song", id=123)
            music.run_command(["play", "--playlist", "--original-id", "456"])
            req.assert_called_with("play_playlist", id=456)

    def test_queue_commands(self):
        with mock.patch.object(music.player, "request", return_value={"success": True}) as req:
            music.run_command(["queue"])
            req.assert_called_with("queue_list")
            music.run_command(["queue", "add", "--original-id", "9", "--next"])
            req.assert_called_with("queue_add", id=9, next=True)
            music.run_command(["queue", "clear"])
            req.assert_called_with("queue_clear")

    def test_song_like_and_lyric(self):
        with mock.patch.object(music.backend, "like", return_value={"success": True}) as like:
            out = music.run_command(["song", "like", "--original-id", "7"])
            like.assert_called_once_with(7, True)
            self.assertTrue(out.startswith("exit=0"))
        with mock.patch.object(music.backend, "lyrics", return_value={"lrc": "[00:00.00] hi"}) as lyric:
            out = music.run_command(["song", "lyric", "--original-id", "7"])
            lyric.assert_called_once_with(7)
            self.assertIn("[00:00.00] hi", out)

    def test_album_tracks(self):
        info = {
            "album": {"id": 5, "name": "任天堂", "artists": [{"name": "G.E.M.邓紫棋"}], "publishTime": 1795104000000},
            "songs": [{"id": 1}],
        }
        rows = [{"id": 1, "name": "任天堂", "artists": ["G.E.M.邓紫棋"], "album": "任天堂", "playable": False, "duration": 1000}]
        with mock.patch.object(music.backend, "album_info", return_value=info), mock.patch.object(
            music.backend, "rows", return_value=rows
        ):
            out = music.run_command(["album", "tracks", "--albumId", "5"])
        data = json.loads(out.split("\n", 1)[1])
        self.assertEqual(data["album"]["publishDate"], "2026-11-19")
        self.assertFalse(data["records"][0]["visible"])

    def test_playlist_create_and_add(self):
        with mock.patch.object(music.backend, "api", return_value={"code": 200, "playlist": {"id": 99}}) as api:
            out = music.run_command(["playlist", "create", "--playlistName", "跑步"])
            self.assertEqual(json.loads(out.split("\n", 1)[1])["id"], 99)
            api.assert_called_once_with("/playlist/create", name="跑步", privacy=0)
            out = music.run_command(["playlist", "add", "--playlistId", "99", "--ids", "1,2"])
            self.assertTrue(out.startswith("exit=0"))
            api.assert_called_with("/playlist/tracks", op="add", pid=99, tracks="1,2")

    def test_user_info_requires_login_message(self):
        with mock.patch.object(music.backend, "account", return_value={"logged_in": False}):
            out = music.run_command(["user", "info"])
        self.assertIn("ada --login", out)


class BackendTests(unittest.TestCase):
    def test_cookie_file_roundtrip_with_temp_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}, clear=False):
                os.environ.pop("ADA_MUSIC_COOKIE", None)
                self.assertEqual(backend.cookie(), "")
                backend.save_cookie("MUSIC_U=abc")
                self.assertEqual(backend.cookie(), "MUSIC_U=abc")
                path = Path(tmp) / "ada" / "music_cookie"
                self.assertTrue(path.exists())
                backend.clear_cookie()
                self.assertEqual(backend.cookie(), "")

    def test_api_base_and_port_env(self):
        with mock.patch.dict(os.environ, {"ADA_API_PORT": "43210"}, clear=False):
            os.environ.pop("ADA_API_URL", None)
            self.assertEqual(backend.api_base(), "http://127.0.0.1:43210")
        with mock.patch.dict(os.environ, {"ADA_API_URL": "http://x:1/"}, clear=False):
            self.assertEqual(backend.api_base(), "http://x:1")

    def test_proxy_url_from_env_and_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text('proxy = "http://127.0.0.1:7890"\n', encoding="utf-8")
            env = {"ADA_CONFIG": str(path)}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(backend.proxy_url(), "http://127.0.0.1:7890")
            env = {"ADA_CONFIG": str(path), "ADA_PROXY": "http://127.0.0.1:8888"}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(backend.proxy_url(), "http://127.0.0.1:8888")
            with mock.patch.dict(os.environ, {"ADA_CONFIG": str(path), "HTTPS_PROXY": "http://127.0.0.1:7890"}, clear=True):
                self.assertEqual(backend.proxy_url(), "http://127.0.0.1:7890")

    def test_api_passes_proxy_to_backend(self):
        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"code": 200, "ok": true}'

        captured = {}

        def fake_urlopen(request, timeout=30):
            captured["url"] = request.full_url
            return Resp()

        with mock.patch.object(backend, "ensure_server"), mock.patch.object(
            backend, "proxy_url", return_value="http://127.0.0.1:7890"
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            backend.api("/song/url/v1", id=1)
        self.assertIn("proxy=http%3A%2F%2F127.0.0.1%3A7890", captured["url"])

    def test_api_retries_on_502_and_succeeds(self):
        import io
        import urllib.error

        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"code": 200, "ok": true}'

        err = urllib.error.HTTPError(
            "http://x", 502, "bad gateway", {}, io.BytesIO(b'{"code":502,"msg":"ETIMEDOUT"}')
        )
        with mock.patch.object(backend, "ensure_server"), mock.patch(
            "urllib.request.urlopen", side_effect=[err, Resp()]
        ) as urlopen, mock.patch("time.sleep"):
            data = backend.api("/test")
        self.assertEqual(data["ok"], True)
        self.assertEqual(urlopen.call_count, 2)

    def test_account_parses_logged_in_payload(self):
        payload = {
            "code": 200,
            "account": {"id": 42, "vipType": 11},
            "profile": {"nickname": "me", "avatarUrl": "http://a"},
        }
        with mock.patch.object(backend, "api", return_value=payload):
            acc = backend.account()
        self.assertTrue(acc["logged_in"])
        self.assertEqual(acc["uid"], 42)
        self.assertEqual(acc["nickname"], "me")
        self.assertEqual(acc["vipType"], 11)

    def test_api_requires_login_on_301(self):
        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"code": 301, "msg": "need login"}).encode()

        with mock.patch.object(backend, "ensure_server"), mock.patch("urllib.request.urlopen", return_value=Resp()):
            with self.assertRaises(backend.BackendError) as ctx:
                backend.api("/user/account")
        self.assertIn("ada --login", str(ctx.exception))

    def test_qr_check_803_saves_cookie(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}, clear=False):
                os.environ.pop("ADA_MUSIC_COOKIE", None)
                with mock.patch.object(
                    backend, "api", return_value={"code": 803, "cookie": "MUSIC_U=xyz", "message": "ok"}
                ):
                    result = backend.qr_check("key")
                self.assertEqual(result["status"], "ok")
                self.assertEqual(backend.cookie(), "MUSIC_U=xyz")

    def test_default_quality_is_highest(self):
        with mock.patch.dict(os.environ, {"ADA_QUALITY": ""}):
            self.assertEqual(backend.quality(), "jymaster")
            self.assertEqual(backend.quality_chain(), ("jymaster", "hires", "lossless", "exhigh", "higher", "standard"))
        with mock.patch.dict(os.environ, {"ADA_QUALITY": "exhigh"}):
            self.assertEqual(backend.quality_chain(), ("exhigh",))

    def test_stream_url_requests_highest_quality_first(self):
        with mock.patch.object(
            backend, "api", return_value={"code": 200, "data": [{"url": "http://x", "level": "jymaster"}]}
        ) as api, mock.patch.dict(os.environ, {"ADA_QUALITY": ""}):
            item = backend.stream_url(1)
        self.assertEqual(item["level"], "jymaster")
        api.assert_called_once_with("/song/url/v1", id=1, level="jymaster")

    def test_stream_url_falls_back_when_highest_unavailable(self):
        responses = [
            {"code": 200, "data": [{"url": None}]},
            {"code": 200, "data": [{"url": "http://x", "level": "lossless"}]},
        ]
        with mock.patch.object(backend, "api", side_effect=responses) as api, mock.patch.dict(
            os.environ, {"ADA_QUALITY": ""}
        ):
            item = backend.stream_url(1)
        self.assertEqual(item["level"], "lossless")
        self.assertEqual([c.kwargs["level"] for c in api.call_args_list], ["jymaster", "hires"])

    def test_stream_url_error_when_no_url(self):
        with mock.patch.object(backend, "api", return_value={"code": 200, "data": [{"url": None}]}):
            with self.assertRaises(backend.BackendError):
                backend.stream_url(1)

    def test_rows_align_privileges_by_id(self):
        songs = [{"id": 1, "name": "a", "ar": [], "al": {}, "dt": 1000}, {"id": 2, "name": "b", "ar": [], "al": {}, "dt": 2000}]
        privs = [{"id": 1, "plLevel": "exhigh", "fee": 0}, {"id": 2, "plLevel": "none", "fee": 1}]
        rows = backend.rows(songs, privs)
        self.assertTrue(rows[0]["playable"])
        self.assertFalse(rows[1]["playable"])
        self.assertTrue(rows[1]["vip"])


class PlayerDaemonTests(unittest.TestCase):
    def test_daemon_reports_package_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                daemon = player_daemon.PlayerDaemon()
                self.assertEqual(daemon.handle({"cmd": "version"})["version"], agent.__version__)

    def test_queue_list_shape_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                daemon = player_daemon.PlayerDaemon()
                daemon.queue = [
                    {"id": 1, "originalId": 1, "name": "A", "artist": "X", "playable": True},
                    {"id": 2, "originalId": 2, "name": "B", "artist": "Y", "playable": True},
                ]
                daemon.pos = 1
                result = daemon.queue_list()
                self.assertEqual(result["queueLength"], 2)
                self.assertFalse(result["queue"][0]["current"])
                self.assertTrue(result["queue"][1]["current"])
                self.assertEqual(result["queue"][1]["label"], "B - Y")
                daemon._save()
                restored = player_daemon.PlayerDaemon()
                self.assertEqual(len(restored.queue), 2)
                self.assertEqual(restored.pos, 1)


class HistoryTests(unittest.TestCase):
    def _cfg(self):
        return config.Config(
            api_key="SECRET-KEY",
            base_url="https://example.test/v1",
            model="m",
            effort="none",
            timeout=5,
        )

    def test_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": "1"}):
                rec = history.start("切歌", self._cfg())
                rec.event("x", a=1)
                rec.finish("ok", 1.0)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_records_run_without_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}
            with mock.patch.dict(os.environ, env):
                rec = history.start("切歌", self._cfg())
                rec.event("model_request", step=0, messages=[])
                rec.finish("ok", 12.3, reply="已切歌")
            files = list(Path(tmp).glob("*.json"))
            self.assertEqual(len(files), 1)
            raw = files[0].read_text(encoding="utf-8")
            self.assertNotIn("SECRET-KEY", raw)
            self.assertNotIn("api_key", raw)
            data = json.loads(raw)
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["user_input"], "切歌")
            self.assertEqual(data["reply"], "已切歌")
            self.assertEqual(len(data["events"]), 1)

    def test_read_history_summary_and_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}
            with mock.patch.dict(os.environ, env):
                rec = history.start("切歌", self._cfg())
                run_id = rec.path.stem
                rec.event(
                    "tool_call",
                    tool="run_music",
                    step=0,
                    command=["ada-music", "next"],
                    output="exit=0\nok",
                    duration_ms=5.0,
                )
                rec.event(
                    "model_response",
                    step=0,
                    response={"choices": [{"message": {"content": "已切歌"}}]},
                    duration_ms=10.0,
                )
                rec.finish("ok", 20.0, reply="已切歌")
                rec2 = history.start("搜索", self._cfg())
                rec2.finish("error", 5.0, error="AgentError: boom", traceback="trace")

                data = json.loads(history.read_history(limit=5))
                self.assertEqual(len(data["runs"]), 2)
                newest = data["runs"][0]
                self.assertEqual(newest["user_input"], "搜索")
                self.assertEqual(newest["status"], "error")
                older = data["runs"][1]
                self.assertEqual(older["id"], run_id)
                self.assertEqual(older["steps"][0]["command"], ["ada-music", "next"])

                detail = json.loads(history.read_history(run_id=run_id))
                run = detail["run"]
                self.assertEqual(run["status"], "ok")
                self.assertEqual(run["events"][0]["output"], "exit=0\nok")
                self.assertEqual(run["events"][1]["content"], "已切歌")

                bad = json.loads(history.read_history(run_id="../etc/passwd"))
                self.assertIn("error", bad)
                missing = json.loads(history.read_history(run_id="nope"))
                self.assertIn("error", missing)

    def test_read_history_excludes_current_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}
            with mock.patch.dict(os.environ, env):
                older = history.start("旧请求", self._cfg())
                older.finish("ok", 1.0, reply="旧回复")
                current = history.start("当前请求", self._cfg())
                current_id = current.path.stem
                data = json.loads(history.read_history(limit=1, exclude_id=current_id))
            self.assertEqual(len(data["runs"]), 1)
            self.assertEqual(data["runs"][0]["user_input"], "旧请求")

    def test_read_history_disabled(self):
        with mock.patch.dict(os.environ, {"ADA_NO_HISTORY": "1"}):
            data = json.loads(history.read_history())
        self.assertIn("error", data)

    def test_prunes_old_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(history.MAX_RUNS + 4):
                (root / f"{i:05d}.json").write_text("{}", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}):
                history.start("切歌", self._cfg())
            files = sorted(root.glob("*.json"))
            self.assertEqual(len(files), history.MAX_RUNS)
            self.assertFalse((root / "00000.json").exists())


class ConfigTests(unittest.TestCase):
    def test_requires_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_CONFIG": str(Path(tmp) / "missing.toml")}
            with mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(config.ConfigError):
                    config.load_config()

    def test_env_overrides_file_and_default_effort(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                'api_key = "file-key"\nbase_url = "https://file/v1"\nmodel = "file-model"\n',
                encoding="utf-8",
            )
            env = {"ADA_CONFIG": str(path), "ADA_API_KEY": "env-key", "ADA_MODEL": "env-model"}
            with mock.patch.dict(os.environ, env, clear=True):
                cfg = config.load_config()
        self.assertEqual(cfg.api_key, "env-key")
        self.assertEqual(cfg.base_url, "https://file/v1")
        self.assertEqual(cfg.model, "env-model")
        self.assertEqual(cfg.effort, "none")

    def test_open_code_env_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "ADA_CONFIG": str(Path(tmp) / "missing.toml"),
                "OPENCODE_API_KEY": "oc-key",
                "ADA_BASE_URL": "https://x/v1",
                "ADA_MODEL": "m",
                "ADA_EFFORT": "low",
                "ADA_TIMEOUT": "12",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                cfg = config.load_config()
        self.assertEqual(cfg.api_key, "oc-key")
        self.assertEqual(cfg.effort, "low")
        self.assertEqual(cfg.timeout, 12.0)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"ADA_NO_HISTORY": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cfg = config.Config(
            api_key="k",
            base_url="https://example.test/v1",
            model="m",
            effort="none",
            timeout=5,
        )

    def test_tool_call_then_final_answer(self):
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "run_music", "arguments": '{"args":["next"]}'},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"content": "已切歌"}}]},
        ]
        snapshots = []

        def fake_chat(cfg, messages):
            snapshots.append([dict(m) for m in messages])
            return responses[len(snapshots) - 1]

        with mock.patch.object(agent, "chat", side_effect=fake_chat), mock.patch.object(
            music, "run_command", return_value="exit=0\n正在切换到下一首"
        ) as run:
            reply = agent.run_agent(self.cfg, "切歌")
        self.assertEqual(reply, "已切歌")
        run.assert_called_once_with(["next"], "切歌", timeout=5)
        self.assertEqual(len(snapshots), 2)
        second_messages = snapshots[1]
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "call_1")
        self.assertIn("正在切换到下一首", second_messages[-1]["content"])

    def test_blocked_tool_call_returns_error_to_model(self):
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_bad",
                                    "type": "function",
                                    "function": {"name": "run_music", "arguments": '{"args":["logout"]}'},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"content": "无法执行"}}]},
        ]
        snapshots = []

        def fake_chat(cfg, messages):
            snapshots.append([dict(m) for m in messages])
            return responses[len(snapshots) - 1]

        with mock.patch.object(agent, "chat", side_effect=fake_chat), mock.patch.object(
            music, "run_command", side_effect=music.MusicError("不允许")
        ):
            reply = agent.run_agent(self.cfg, "退出登录")
        self.assertEqual(reply, "无法执行")
        self.assertIn("不允许", snapshots[1][-1]["content"])

    def test_no_choices_raises(self):
        with mock.patch.object(agent, "chat", return_value={"choices": []}):
            with self.assertRaises(agent.AgentError):
                agent.run_agent(self.cfg, "切歌")

    def test_writes_history_with_events_and_transcript(self):
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "run_music", "arguments": '{"args":["next"]}'},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"content": "已切歌"}}]},
        ]
        cfg = config.Config(
            api_key="SECRET-KEY",
            base_url="https://example.test/v1",
            model="m",
            effort="none",
            timeout=5,
        )
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}
            with mock.patch.dict(os.environ, env), mock.patch.object(
                agent, "chat", side_effect=responses
            ), mock.patch.object(music, "run_command", return_value="exit=0\nok"):
                reply = agent.run_agent(cfg, "切歌")
            self.assertEqual(reply, "已切歌")
            raw = next(Path(tmp).glob("*.json")).read_text(encoding="utf-8")
            self.assertNotIn("SECRET-KEY", raw)
            data = json.loads(raw)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["reply"], "已切歌")
        types = [e["type"] for e in data["events"]]
        self.assertEqual(types, ["model_request", "model_response", "tool_call", "model_request", "model_response"])
        tool_event = data["events"][2]
        self.assertEqual(tool_event["command"], ["ada-music", "next"])
        self.assertEqual(tool_event["output"], "exit=0\nok")
        self.assertEqual(data["transcript"][-1]["content"], "已切歌")

    def test_repeat_guard_stops_identical_commands(self):
        def tool_response(args):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_x",
                                    "type": "function",
                                    "function": {"name": "run_music", "arguments": json.dumps({"args": args})},
                                }
                            ],
                        }
                    }
                ]
            }

        snapshots = []

        def fake_chat(cfg, messages):
            snapshots.append([dict(m) for m in messages])
            return tool_response(["state"])

        with mock.patch.object(agent, "chat", side_effect=fake_chat), mock.patch.object(
            music, "run_command", return_value="exit=0\nok"
        ) as run:
            with self.assertRaises(agent.AgentError):
                agent.run_agent(self.cfg, "状态")
        self.assertEqual(run.call_count, agent.MAX_REPEATS)
        self.assertIn("repeated", snapshots[3][-1]["content"])
        self.assertEqual(len(snapshots), agent.MAX_STEPS)

    def test_read_history_tool_route(self):
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_h",
                                    "type": "function",
                                    "function": {"name": "read_history", "arguments": '{"limit": 1}'},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"content": "上次记录了切歌"}}]},
        ]
        snapshots = []

        def fake_chat(cfg, messages):
            snapshots.append([dict(m) for m in messages])
            return responses[len(snapshots) - 1]

        with mock.patch.object(agent, "chat", side_effect=fake_chat), mock.patch.object(
            history, "read_history", return_value='{"runs":[{"error":"boom"}]}'
        ) as read:
            reply = agent.run_agent(self.cfg, "上次为什么失败")
        self.assertEqual(reply, "上次记录了切歌")
        read.assert_called_once_with(limit=1, run_id=None, exclude_id=None)
        self.assertIn("boom", snapshots[1][-1]["content"])

    def test_history_records_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ADA_HISTORY_DIR": tmp, "ADA_NO_HISTORY": ""}
            with mock.patch.dict(os.environ, env), mock.patch.object(
                agent, "chat", side_effect=agent.AgentError("boom")
            ):
                with self.assertRaises(agent.AgentError):
                    agent.run_agent(self.cfg, "切歌")
            data = json.loads(next(Path(tmp).glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "error")
        self.assertIn("boom", data["error"])
        self.assertTrue(data["traceback"])

    def test_endpoint_normalization(self):
        self.assertEqual(agent.endpoint("https://x/v1"), "https://x/v1/chat/completions")
        self.assertEqual(agent.endpoint("https://x/v1/"), "https://x/v1/chat/completions")
        self.assertEqual(agent.endpoint("https://x/v1/chat/completions"), "https://x/v1/chat/completions")


class I18nTests(unittest.TestCase):
    def test_default_is_english(self):
        with mock.patch.dict(os.environ, {"ADA_LANG": "", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"}, clear=False):
            os.environ.pop("LC_MESSAGES", None)
            self.assertEqual(i18n.lang(), "en")
            self.assertIn("Usage:", cli.usage())
            self.assertIn("Built-in music commands", music.usage())
            self.assertIn("You are Ada", agent.system_prompt())
            self.assertIn("Run Ada built-in music commands", agent.build_tools()[0]["function"]["description"])

    def test_chinese_override(self):
        with mock.patch.dict(os.environ, {"ADA_LANG": "zh"}):
            self.assertEqual(i18n.lang(), "zh")
            self.assertIn("用法:", cli.usage())
            self.assertIn("内置音乐后端命令", music.usage())
            self.assertIn("你是 Ada", agent.system_prompt())
            self.assertIn("执行 Ada 内置音乐命令", agent.build_tools()[0]["function"]["description"])
            self.assertEqual(i18n.t("Missing ID argument"), "缺少 ID 参数")

    def test_zh_locale_detected_and_other_locales_fallback(self):
        with mock.patch.dict(
            os.environ, {"ADA_LANG": "", "LC_ALL": "zh_CN.UTF-8", "LANG": "zh_CN.UTF-8"}, clear=False
        ):
            os.environ.pop("LC_MESSAGES", None)
            self.assertEqual(i18n.lang(), "zh")
        with mock.patch.dict(
            os.environ, {"ADA_LANG": "", "LC_ALL": "fr_FR.UTF-8", "LANG": "fr_FR.UTF-8"}, clear=False
        ):
            os.environ.pop("LC_MESSAGES", None)
            self.assertEqual(i18n.lang(), "en")


class CliTests(unittest.TestCase):
    def test_help(self):
        with mock.patch("sys.stdout") as out:
            self.assertEqual(cli.main([]), 0)
            out.write.assert_called()

    def test_every_agent_tool_has_cli_command(self):
        tool_names = {tool["function"]["name"] for tool in agent.TOOLS}
        cli_names = {name for name, _, _ in cli.TOOL_USAGE}
        self.assertEqual(tool_names, cli_names)

    def test_direct_music_command(self):
        with mock.patch.object(cli.music, "run_command", return_value='exit=0\n{"success":true}') as run, mock.patch(
            "sys.stdout"
        ) as out:
            self.assertEqual(cli.main(["music", "state"]), 0)
        run.assert_called_once_with(["state"], max_output=None)
        text = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn('"success": true', text)

    def test_direct_run_music_alias_and_error_code(self):
        with mock.patch.object(
            cli.music, "run_command", return_value='exit=1\n{"success":false,"message":"bad"}'
        ) as run, mock.patch("sys.stdout"):
            self.assertEqual(cli.main(["run_music", "play", "--song", "--original-id", "1"]), 1)
        run.assert_called_once_with(["play", "--song", "--original-id", "1"], max_output=None)

    def test_direct_history_command(self):
        with mock.patch.object(cli.history, "read_history", return_value='{"runs":[]}') as read, mock.patch(
            "sys.stdout"
        ):
            self.assertEqual(cli.main(["history", "--limit", "2", "--run-id", "abc"]), 0)
        read.assert_called_once_with(limit=2, run_id="abc")

    def test_direct_history_error_and_bad_args(self):
        with mock.patch.object(cli.history, "read_history", return_value='{"error":"missing"}'), mock.patch("sys.stdout"):
            self.assertEqual(cli.main(["read_history", "--run-id", "abc"]), 1)
        with mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["history", "--limit", "bad"]), 2)

    def test_direct_tools_listing(self):
        with mock.patch("sys.stdout") as out:
            self.assertEqual(cli.main(["tools"]), 0)
        text = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("run_music", text)
        self.assertIn("read_history", text)

    def test_config_error(self):
        with mock.patch.object(cli, "load_config", side_effect=config.ConfigError("bad")), mock.patch(
            "sys.stderr"
        ):
            self.assertEqual(cli.main(["切歌"]), 2)

    def test_success(self):
        cfg = config.Config(api_key="k", base_url="u", model="m", effort="none", timeout=5)
        with mock.patch.object(cli, "load_config", return_value=cfg), mock.patch.object(
            cli, "run_agent", return_value="已切歌"
        ), mock.patch("sys.stdout") as out:
            self.assertEqual(cli.main(["切歌"]), 0)
            self.assertEqual("".join(call.args[0] for call in out.write.call_args_list), "已切歌\n")

    def test_login_polls_until_ok(self):
        with mock.patch.object(backend, "qr_start", return_value={"key": "k", "url": "https://x", "png": None}), mock.patch.object(
            backend, "qr_check", side_effect=[{"status": "scanned", "message": "scanned"}, {"status": "ok"}]
        ), mock.patch("time.sleep"), mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["--login"]), 0)

    def test_login_failure(self):
        with mock.patch.object(backend, "qr_start", side_effect=backend.BackendError("timeout")), mock.patch(
            "sys.stderr"
        ):
            self.assertEqual(cli.main(["--login"]), 1)

    def test_logout(self):
        with mock.patch.object(backend, "logout") as logout, mock.patch("sys.stdout"):
            self.assertEqual(cli.main(["--logout"]), 0)
            logout.assert_called_once()


if __name__ == "__main__":
    unittest.main()
