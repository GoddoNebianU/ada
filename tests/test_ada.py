import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ada import agent, cli, config, ncm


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


class AgentTests(unittest.TestCase):
    def setUp(self):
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
