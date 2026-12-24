import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ada import agent, cli, config, history, ncm


class ValidateTests(unittest.TestCase):
    def test_allows_playback_commands(self):
        self.assertEqual(ncm.validate(["next"]), ["next"])
        self.assertEqual(ncm.validate(["state"]), ["state"])

    def test_blocks_dangerous_top_level(self):
        for cmd in ("login", "logout", "config", "cloudupload", "aisong"):
            with self.assertRaises(ncm.NcmError):
                ncm.validate([cmd])

    def test_blocks_dangerous_subcommands(self):
        with self.assertRaises(ncm.NcmError):
            ncm.validate(["comment", "post"])
        with self.assertRaises(ncm.NcmError):
            ncm.validate(["podcast", "voiceUpload"])

    def test_rejects_invalid_args(self):
        with self.assertRaises(ncm.NcmError):
            ncm.validate([])
        with self.assertRaises(ncm.NcmError):
            ncm.validate(["--help"])
        with self.assertRaises(ncm.NcmError):
            ncm.validate([1])


class RunTests(unittest.TestCase):
    def _run(self, args, stdout='{"a": 1}', stderr="", returncode=0):
        proc = subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr=stderr)
        with mock.patch.object(subprocess, "run", return_value=proc) as run:
            result = ncm.run(args, "用户原话")
        return result, run.call_args.args[0]

    def test_playback_does_not_append_user_input(self):
        result, argv = self._run(["next"])
        self.assertEqual(argv, ["ncm-cli", "next"])
        self.assertIn("exit=0", result)

    def test_non_playback_appends_user_input(self):
        _, argv = self._run(["search", "song", "--keyword", "晴天"])
        self.assertEqual(argv, ["ncm-cli", "search", "song", "--keyword", "晴天", "--userInput", "用户原话"])

    def test_existing_user_input_not_duplicated(self):
        _, argv = self._run(["search", "song", "--keyword", "晴天", "--userInput", "x"])
        self.assertEqual(argv.count("--userInput"), 1)

    def test_compacts_json_and_truncates(self):
        result, _ = self._run(["state"], stdout='{\n  "a": 1\n}')
        self.assertIn('exit=0\n{"a":1}', result)
        long_result, _ = self._run(["state"], stdout="x" * (ncm.MAX_OUTPUT_CHARS + 50))
        self.assertLessEqual(len(long_result), ncm.MAX_OUTPUT_CHARS + 100)
        self.assertIn("已截断", long_result)

    def test_condenses_search_records(self):
        payload = {
            "code": 200,
            "data": {
                "recordCount": 2,
                "records": [
                    {
                        "originalId": 123,
                        "id": "ABC",
                        "name": "晴天",
                        "duration": 269000,
                        "visible": True,
                        "artists": [{"name": "周杰伦", "id": "X", "coverImgUrl": None}],
                        "album": {"name": "叶惠美", "id": "Y"},
                        "jumpUrl": "orpheus://song/123",
                        "coverImgUrl": "http://example/cover.jpg",
                    }
                ],
            },
        }
        result, _ = self._run(["search", "song", "--keyword", "晴天"], stdout=json.dumps(payload, ensure_ascii=False))
        body = result.split("\n", 1)[1]
        compact = json.loads(body)
        self.assertEqual(compact["recordCount"], 2)
        rec = compact["records"][0]
        self.assertEqual(rec["originalId"], 123)
        self.assertEqual(rec["id"], "ABC")
        self.assertEqual(rec["artists"], ["周杰伦"])
        self.assertEqual(rec["album"], "叶惠美")
        self.assertEqual(rec["durationSec"], 269)
        self.assertTrue(rec["visible"])
        self.assertNotIn("jumpUrl", rec)
        self.assertNotIn("coverImgUrl", rec)

    def test_condenses_album_and_track_lists(self):
        album_payload = {
            "code": 200,
            "data": {
                "recordCount": 1,
                "records": [
                    {
                        "originalId": 410146610,
                        "id": "E2DA0D2E3D7B4611FBAF046A2E428B19",
                        "name": "任天堂",
                        "publishTime": 1795104000000,
                        "company": "G Nation Limited",
                        "artists": [{"name": "G.E.M.邓紫棋", "id": "X"}],
                        "coverImgUrl": "http://example/cover.jpg",
                    }
                ],
            },
        }
        result, _ = self._run(["search", "album", "--keyword", "邓紫棋"], stdout=json.dumps(album_payload))
        rec = json.loads(result.split("\n", 1)[1])["records"][0]
        self.assertEqual(rec["publishDate"], "2026-11-19")
        self.assertEqual(rec["artists"], ["G.E.M.邓紫棋"])
        self.assertNotIn("coverImgUrl", rec)

        tracks_payload = {
            "code": 200,
            "data": [
                {
                    "originalId": 3461983295,
                    "id": "56DC8AB919731F211EE3BFEE99F1206B",
                    "name": "任天堂",
                    "duration": 213515,
                    "visible": False,
                    "artists": [{"name": "G.E.M.邓紫棋"}],
                    "album": {"name": "任天堂"},
                    "jumpUrl": "orpheus://song/3461983295",
                }
            ],
        }
        result, _ = self._run(["album", "tracks", "--albumId", "X"], stdout=json.dumps(tracks_payload))
        rec = json.loads(result.split("\n", 1)[1])["records"][0]
        self.assertEqual(rec["originalId"], 3461983295)
        self.assertFalse(rec["visible"])
        self.assertEqual(rec["durationSec"], 214)

    def test_condenses_search_all_sections(self):
        payload = {
            "code": 200,
            "data": {
                "songs": [
                    {
                        "originalId": 1,
                        "id": "A",
                        "name": "s",
                        "duration": 1000,
                        "visible": True,
                        "artists": [{"name": "a"}],
                        "album": {"name": "al"},
                    }
                ],
                "albums": [
                    {"originalId": 2, "id": "B", "name": "al", "publishTime": 0, "artists": [], "coverImgUrl": "x"}
                ],
                "artists": [{"originalId": 3, "id": "C", "name": "ar", "musicSize": 10, "coverImgUrl": "x"}],
                "playlists": [
                    {"originalId": 4, "id": "D", "name": "pl", "trackCount": 5, "creatorNickName": "c", "playCount": 9}
                ],
            },
        }
        result, _ = self._run(["search", "all", "--keyword", "x"], stdout=json.dumps(payload))
        data = json.loads(result.split("\n", 1)[1])
        self.assertEqual(data["songs"][0]["name"], "s")
        self.assertEqual(data["albums"][0]["publishDate"], "1970-01-01")
        self.assertEqual(data["artists"][0]["musicSize"], 10)
        self.assertEqual(data["playlists"][0]["trackCount"], 5)
        self.assertNotIn("coverImgUrl", result)

    def test_includes_stderr(self):
        result, _ = self._run(["state"], stdout="", stderr="boom", returncode=1)
        self.assertIn("exit=1", result)
        self.assertIn("boom", result)

    def test_missing_binary(self):
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaises(ncm.NcmError):
                ncm.run(["state"], "x")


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
            env = {
                "ADA_CONFIG": str(path),
                "ADA_API_KEY": "env-key",
                "ADA_MODEL": "env-model",
            }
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
                    tool="run_ncm",
                    step=0,
                    command=["ncm-cli", "next"],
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
                self.assertEqual(newest["error"], "AgentError: boom")
                older = data["runs"][1]
                self.assertEqual(older["id"], run_id)
                self.assertEqual(older["reply"], "已切歌")
                self.assertEqual(older["steps"][0]["command"], ["ncm-cli", "next"])

                detail = json.loads(history.read_history(run_id=run_id))
                run = detail["run"]
                self.assertEqual(run["status"], "ok")
                self.assertEqual(run["events"][0]["type"], "tool_call")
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
                                    "function": {"name": "run_ncm", "arguments": '{"args":["next"]}'},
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
            ncm, "run", return_value="exit=0\n正在切换到下一首"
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
                                    "function": {"name": "run_ncm", "arguments": '{"args":["logout"]}'},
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
            ncm, "run", side_effect=ncm.NcmError("不允许")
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
                                    "function": {"name": "run_ncm", "arguments": '{"args":["next"]}'},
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
            ), mock.patch.object(ncm, "run", return_value="exit=0\n正在切换到下一首"):
                reply = agent.run_agent(cfg, "切歌")
            self.assertEqual(reply, "已切歌")
            files = list(Path(tmp).glob("*.json"))
            self.assertEqual(len(files), 1)
            raw = files[0].read_text(encoding="utf-8")
            self.assertNotIn("SECRET-KEY", raw)
            data = json.loads(raw)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["reply"], "已切歌")
        types = [e["type"] for e in data["events"]]
        self.assertEqual(types, ["model_request", "model_response", "tool_call", "model_request", "model_response"])
        tool_event = data["events"][2]
        self.assertEqual(tool_event["command"], ["ncm-cli", "next"])
        self.assertEqual(tool_event["output"], "exit=0\n正在切换到下一首")
        self.assertIsInstance(tool_event["duration_ms"], float)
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
                                    "function": {"name": "run_ncm", "arguments": json.dumps({"args": args})},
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
            ncm, "run", return_value="exit=0\nok"
        ) as run:
            with self.assertRaises(agent.AgentError):
                agent.run_agent(self.cfg, "状态")
        self.assertEqual(run.call_count, agent.MAX_REPEATS)
        self.assertIn("重复", snapshots[3][-1]["content"])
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


class CliTests(unittest.TestCase):
    def test_help(self):
        with mock.patch("sys.stdout") as out:
            self.assertEqual(cli.main([]), 0)
            out.write.assert_called()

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


if __name__ == "__main__":
    unittest.main()
