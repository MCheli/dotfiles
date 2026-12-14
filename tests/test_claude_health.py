"""Tests for bin/claude-health with faked commands, pushes and clock.

Run:  python3 -m unittest tests/test_claude_health.py
"""

import importlib.machinery
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "claude-health"


def load_module():
    loader = importlib.machinery.SourceFileLoader("claude_health", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod  # dataclasses with string annotations look the module up here
    loader.exec_module(mod)
    return mod


ch = load_module()
NOW = 1_800_000_000.0
Usage = namedtuple("Usage", "total used free")

PS_OK = """    1     0 /sbin/launchd
 8436     1 /Users/mcheli-mini/.local/bin/claude daemon run
 9139  8436 claude bg-pty-host --bg-pty-host /tmp/x.sock 200 50 -- /x/versions/2.1.332 --bg-spare /tmp/y
"""
LAUNCHCTL_LIST = '{\n\t"Label" = "com.markcheli.claude-daemon";\n\t"PID" = 8436;\n};'


class FakeRunner:
    """Answers run(argv, timeout) by the first matching key (a tuple prefix of argv[1:] or argv[0])."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, argv, timeout, stdin=None):
        self.calls.append(list(argv))
        for key, value in self.answers.items():
            if tuple(argv[: len(key)]) == key:
                return value() if callable(value) else value
        return ch.Run(0, "", "")


def ok(out=""):
    return ch.Run(0, out, "")


def healthy_answers(cfg):
    return {
        (cfg.claude, "--version"): ok("2.1.332 (Claude Code)\n"),
        (cfg.claude, "auth", "status"): ok(json.dumps({"loggedIn": True, "authMethod": "claude.ai"})),
        (cfg.claude, "agents", "--json"): ok(json.dumps([{"id": "a", "state": "done"}])),
        (ch.PS,): ok(PS_OK),
        (ch.LAUNCHCTL, "list"): ok(LAUNCHCTL_LIST),
        (cfg.node,): ok(),
        (cfg.gh,): ok("MCheli\n"),
    }


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = ch.Config(log_dir=Path(self.tmp.name) / "logs", uid=501)
        self.pushes = []
        self.push_ok = True

    def tearDown(self):
        self.tmp.cleanup()

    def pusher(self, title, message, priority, tags):
        self.pushes.append((title, message, priority))
        return self.push_ok, "fake"

    def checks_with(self, overrides=None, agents=None):
        """A run_checks stand-in: all pass except the named overrides."""
        names = ["claude-version", "claude-auth", "claude-agents", "daemon", "lan-node", "lan-self",
                 "github", "disk"]
        overrides = overrides or {}

        def fn(cfg):
            res = [ch.Result(n, n not in overrides, overrides.get(n, "ok")) for n in names]
            return res, agents if agents is not None else [{"id": "a", "state": "done"}]
        return fn

    def pass_(self, overrides=None, now=NOW, agents=None, runner=None, healer=None):
        return ch.one_pass(self.cfg, runner=runner or FakeRunner({}), pusher=self.pusher, now=now,
                           checks=self.checks_with(overrides, agents),
                           healer=healer or (lambda c: "fake heal"), sleep=lambda s: None,
                           out=io.StringIO())


class LastRunTests(Harness):
    def test_last_run_lists_every_result(self):
        self.pass_({"github": "gh api user exited 1", "lan-node": "EHOSTUNREACH"})
        data = json.loads(self.cfg.last_run_file.read_text())
        self.assertEqual(data["exit"], 1)
        self.assertEqual(len(data["results"]), 8)
        by = {r["name"]: r for r in data["results"]}
        self.assertFalse(by["github"]["ok"])
        self.assertTrue(by["lan-node"]["warn_only"])
        self.assertTrue(by["disk"]["ok"])

    def test_dry_run_writes_no_last_run(self):
        self.cfg.dry_run = True
        self.pass_()
        self.assertFalse(self.cfg.last_run_file.exists())


class CheckTests(Harness):
    def test_all_healthy(self):
        runner = FakeRunner(healthy_answers(self.cfg))
        results, agents = ch.run_checks(self.cfg, runner)
        bad = [r for r in results if not r.ok and r.name not in ("lan-self", "disk")]
        self.assertEqual(bad, [])
        self.assertEqual(len(agents), 1)

    def test_hung_cli_is_reported(self):
        runner = FakeRunner({(self.cfg.claude, "--version"): ch.Run(None, "", "", timed_out=True)})
        r = ch.check_claude_version(self.cfg, runner)
        self.assertFalse(r.ok)
        self.assertIn("did not answer within 20 s", r.detail)

    def test_real_timeout_kills_the_command(self):
        r = ch.run([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
        self.assertTrue(r.timed_out)
        self.assertLess(r.seconds, 10)

    def test_not_logged_in(self):
        runner = FakeRunner({(self.cfg.claude, "auth", "status"): ok('{"loggedIn": false}')})
        self.assertFalse(ch.check_claude_auth(self.cfg, runner).ok)

    def test_auth_detail_has_no_email(self):
        runner = FakeRunner({(self.cfg.claude, "auth", "status"):
                             ok(json.dumps({"loggedIn": True, "email": "someone@example.com"}))})
        self.assertNotIn("@", ch.check_claude_auth(self.cfg, runner).detail)

    def test_daemon_ok(self):
        runner = FakeRunner(healthy_answers(self.cfg))
        self.assertTrue(ch.check_daemon(self.cfg, runner).ok)

    def test_two_daemons(self):
        ps = PS_OK + " 9999  4242 /Users/mcheli-mini/.local/share/claude/versions/2.1.300 daemon run\n"
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok(ps)})
        r = ch.check_daemon(self.cfg, runner)
        self.assertFalse(r.ok)
        self.assertTrue(ch.daemon_heal_wanted(r))

    def test_daemon_not_under_launchd(self):
        ps = " 9999  4242 /Users/mcheli-mini/.local/bin/claude daemon run\n"
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok(ps)})
        r = ch.check_daemon(self.cfg, runner)
        self.assertIn("not started by launchd", r.detail)
        self.assertTrue(ch.daemon_heal_wanted(r))

    def test_daemon_pid_differs_from_launchd_job(self):
        ps = " 9999     1 /Users/mcheli-mini/.local/bin/claude daemon run\n"
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok(ps)})
        r = ch.check_daemon(self.cfg, runner)
        self.assertFalse(r.ok)
        self.assertTrue(ch.daemon_heal_wanted(r))

    def test_daemon_runs_but_launchd_job_has_no_pid(self):
        ps = " 9999     1 /Users/mcheli-mini/.local/bin/claude daemon run\n"
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok(ps),
                             (ch.LAUNCHCTL, "list"): ok('{\n\t"Label" = "x";\n};\n')})
        r = ch.check_daemon(self.cfg, runner)
        self.assertIn("has no pid", r.detail)
        self.assertTrue(ch.daemon_heal_wanted(r))

    def test_daemon_runs_but_launchd_job_not_loaded_is_alert_only(self):
        ps = " 9999     1 /Users/mcheli-mini/.local/bin/claude daemon run\n"
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok(ps),
                             (ch.LAUNCHCTL, "list"): ch.Run(113, "", "Could not find service")})
        r = ch.check_daemon(self.cfg, runner)
        self.assertIn("is not loaded", r.detail)
        self.assertFalse(ch.daemon_heal_wanted(r))

    def test_no_daemon_is_alert_only(self):
        runner = FakeRunner({**healthy_answers(self.cfg), (ch.PS,): ok("    1     0 /sbin/launchd\n")})
        r = ch.check_daemon(self.cfg, runner)
        self.assertFalse(r.ok)
        self.assertFalse(ch.daemon_heal_wanted(r))

    def test_bg_sessions_are_not_daemons(self):
        self.assertEqual(ch.find_daemons(PS_OK), [(8436, 1)])

    def test_node_lan_failure_names_permission(self):
        runner = FakeRunner({(self.cfg.node,): ch.Run(3, "", "EHOSTUNREACH\n")})
        r = ch.check_lan_node(self.cfg, runner)
        self.assertFalse(r.ok)
        self.assertIn("Local Network", r.detail)

    def test_self_lan_failure(self):
        def refuse(addr, timeout):
            raise OSError(65, "No route to host")
        r = ch.check_lan_self(self.cfg, connector=refuse)
        self.assertFalse(r.ok)
        self.assertIn("No route to host", r.detail)

    def test_github_no_login(self):
        runner = FakeRunner({(self.cfg.gh,): ok("\n")})
        self.assertFalse(ch.check_github(self.cfg, runner).ok)

    def test_disk(self):
        self.assertTrue(ch.check_disk(self.cfg, usage=lambda p: Usage(100, 80, 20)).ok)
        self.assertFalse(ch.check_disk(self.cfg, usage=lambda p: Usage(100, 91, 9)).ok)
        self.assertFalse(ch.check_disk(self.cfg, usage=lambda p: Usage(100, 90, 10)).ok)


class AlertTests(Harness):
    def test_success_is_silent(self):
        self.assertEqual(self.pass_(), 0)
        self.assertEqual(self.pushes, [])

    def test_failure_pushes_once_per_hour_then_recovers(self):
        fail = {"github": "`gh api user` returned no login"}
        self.assertEqual(self.pass_(fail, now=NOW), 1)
        self.assertEqual(len(self.pushes), 1)
        self.assertEqual(self.pushes[0][2], 4)
        self.assertIn("returned no login", self.pushes[0][1])
        self.pass_(fail, now=NOW + 900)
        self.pass_(fail, now=NOW + 2700)
        self.assertEqual(len(self.pushes), 1)
        self.pass_(fail, now=NOW + 3600)
        self.assertEqual(len(self.pushes), 2)
        self.pass_(now=NOW + 4500)
        self.assertEqual(len(self.pushes), 3)
        self.assertIn("recovered", self.pushes[2][0])
        self.assertEqual(self.pushes[2][2], 2)
        self.pass_(now=NOW + 5400)
        self.assertEqual(len(self.pushes), 3)

    def test_new_failure_pushes_even_while_another_is_quiet(self):
        self.pass_({"disk": "low"}, now=NOW)
        self.pass_({"disk": "low", "github": "no login"}, now=NOW + 900)
        self.assertEqual(len(self.pushes), 2)
        self.assertIn("no login", self.pushes[1][1])
        self.assertIn("Still failing (already reported): disk", self.pushes[1][1])

    def test_failed_push_is_retried_next_run(self):
        self.push_ok = False
        self.pass_({"disk": "low"}, now=NOW)
        self.push_ok = True
        self.pass_({"disk": "low"}, now=NOW + 900)
        self.assertEqual(len(self.pushes), 2)

    def test_dry_run_sends_and_saves_nothing(self):
        self.cfg.dry_run = True
        self.pass_({"disk": "low"})
        self.assertEqual(self.pushes, [])
        self.assertFalse(self.cfg.state_file.exists())

    def test_lan_node_is_a_warning_only(self):
        fail = {"lan-node": "node could not connect to 192.168.1.179:443: EHOSTUNREACH"}
        self.assertEqual(self.pass_(fail, now=NOW), 0)
        self.pass_(fail, now=NOW + 3600)
        self.assertEqual(self.pushes, [])
        state = json.loads(self.cfg.state_file.read_text())
        self.assertNotIn("lan-node", state["checks"])
        self.assertIn("EHOSTUNREACH", state["warnings"]["lan-node"]["detail"])
        self.assertEqual(state["warnings"]["lan-node"]["since"], NOW)
        log = self.cfg.log_file.read_text()
        self.assertIn("PASS all alerting checks; WARN lan-node:", log)
        self.pass_(now=NOW + 4500)
        self.assertEqual(self.pushes, [])
        self.assertNotIn("warnings", json.loads(self.cfg.state_file.read_text()))

    def test_lan_self_still_alerts(self):
        self.assertEqual(self.pass_({"lan-self": "No route to host"}), 1)
        self.assertEqual(len(self.pushes), 1)

    def test_old_lan_node_alert_is_cleared_without_recovered_push(self):
        self.cfg.log_dir.mkdir(parents=True)
        self.cfg.state_file.write_text(json.dumps({"checks": {"lan-node": {
            "detail": "EHOSTUNREACH", "last_push": NOW - 600, "since": NOW - 600}}}))
        self.pass_({"lan-node": "EHOSTUNREACH"}, now=NOW)
        state = json.loads(self.cfg.state_file.read_text())
        self.assertEqual(state["checks"], {})
        self.assertEqual(state["warnings"]["lan-node"]["since"], NOW - 600)
        self.pass_(now=NOW + 900)
        self.assertEqual(self.pushes, [])

    def test_test_push(self):
        self.assertEqual(ch.send_test_push(self.cfg, pusher=self.pusher, out=io.StringIO()), 0)
        self.assertEqual(self.pushes[0][0], "Mac mini health check test")
        self.assertEqual(self.pushes[0][2], 2)


class HealTests(Harness):
    STRAY = {"daemon": "the Claude daemon (pid 9999) was not started by launchd (parent pid 4242)"}

    def healthy_daemon_runner(self):
        return FakeRunner(healthy_answers(self.cfg))

    def test_heals_when_no_session_is_working(self):
        healed = []
        rc = self.pass_(self.STRAY, runner=self.healthy_daemon_runner(),
                        healer=lambda c: healed.append(1) or "ok; ok")
        self.assertEqual(healed, [1])
        self.assertEqual(rc, 0)  # the re-check after the restart passes
        self.assertEqual(len(self.pushes), 1)
        self.assertIn("restarted the daemon", self.pushes[0][1])

    def test_only_alerts_when_a_session_is_working(self):
        healed = []
        self.pass_(self.STRAY, agents=[{"id": "x", "name": "busy-one", "state": "working"}],
                   healer=lambda c: healed.append(1) or "x")
        self.assertEqual(healed, [])
        self.assertIn("busy-one", self.pushes[0][1])
        self.assertIn("Did not restart", self.pushes[0][1])

    def test_heal_at_most_once_an_hour_and_note_does_not_repeat(self):
        healed = []
        broken = FakeRunner({**healthy_answers(self.cfg),
                             (ch.PS,): ok(" 9999  4242 /x/claude daemon run\n")})
        heal = lambda c: healed.append(1) or "ok; ok"
        self.pass_(self.STRAY, runner=broken, healer=heal, now=NOW)
        self.pass_(self.STRAY, runner=broken, healer=heal, now=NOW + 900)
        self.pass_(self.STRAY, runner=broken, healer=heal, now=NOW + 1800)
        self.assertEqual(healed, [1])
        self.assertEqual(len(self.pushes), 1)

    def test_no_heal_when_agents_unknown(self):
        healed = []

        def checks(cfg):
            res = [ch.Result("claude-agents", False, "hung"),
                   ch.Result("daemon", False, self.STRAY["daemon"])]
            return res, None
        ch.one_pass(self.cfg, runner=FakeRunner({}), pusher=self.pusher, now=NOW, checks=checks,
                    healer=lambda c: healed.append(1) or "x", sleep=lambda s: None, out=io.StringIO())
        self.assertEqual(healed, [])

    def test_heal_commands(self):
        runner = FakeRunner({})
        ch.heal_daemon(self.cfg, runner)
        self.assertEqual(runner.calls[0], [self.cfg.claude, "daemon", "stop", "--any"])
        self.assertEqual(runner.calls[1], [ch.LAUNCHCTL, "kickstart", "-k", "gui/501/com.markcheli.claude-daemon"])


class PushTests(unittest.TestCase):
    def test_token_never_on_argv(self):
        secret = "tk_SECRETSECRET"
        runner = FakeRunner({(ch.AGENT_OP,): ok(secret + "\n"), (ch.CURL,): ok()})
        sent, how = ch.ntfy_push("t", "m", 4, ["warning"], runner)
        self.assertTrue(sent)
        for argv in runner.calls:
            self.assertFalse(any(secret in a for a in argv), argv)
        self.assertIn("192.168.1.179:30105", how)

    def test_falls_back_to_public_url(self):
        answers = iter([ch.Run(7, "", "connect failed"), ok()])
        runner = FakeRunner({(ch.AGENT_OP,): ok("tk\n"), (ch.CURL,): lambda: next(answers)})
        sent, how = ch.ntfy_push("t", "m", 4, [], runner)
        self.assertTrue(sent)
        self.assertIn("ntfy.markcheli.com", how)

    def test_no_token(self):
        runner = FakeRunner({(ch.AGENT_OP,): ch.Run(1, "", "nope")})
        self.assertEqual(ch.ntfy_push("t", "m", 4, [], runner)[0], False)


class PlistTests(unittest.TestCase):
    def test_template_is_valid_and_complete(self):
        text = (SCRIPT.parent.parent / "launchd" / "com.markcheli.claude-health.plist.in").read_text()
        text = text.replace("@HOME@", "/Users/x").replace("@SCRIPT@", "/Users/x/bin/claude-health")
        with tempfile.NamedTemporaryFile("w", suffix=".plist", delete=False) as fh:
            fh.write(text)
        import plistlib
        data = plistlib.loads(Path(fh.name).read_bytes())
        self.assertEqual(data["Label"], "com.markcheli.claude-health")
        self.assertEqual(data["StartInterval"], 900)
        self.assertTrue(data["RunAtLoad"])
        self.assertTrue(all(a.startswith("/") or a == "-I" for a in data["ProgramArguments"]))
        self.assertIn("/Library/Logs/claude-health/", data["StandardOutPath"])


if __name__ == "__main__":
    unittest.main()
