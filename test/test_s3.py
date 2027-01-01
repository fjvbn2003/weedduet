"""A small, explicit S3 policy. All tests in this module are offline."""

import argparse
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CLI = Path(__file__).resolve().parents[1] / "bin/weedduet"
tool = runpy.run_path(str(CLI))


def sample(bucket="orders", write=False):
    actions = ["Read:" + bucket, "List:" + bucket]
    if write:
        actions.append("Write:" + bucket)
    return {
        "identities": [
            {
                "name": "app",
                "credentials": [{"accessKey": "Z" * 20, "secretKey": "a" * 40}],
                "actions": actions,
            }
        ]
    }


class Policy(unittest.TestCase):
    def setUp(self):
        # Simulate an installed copy. A contributor's checkout (and TMPDIR)
        # can contain characters that are forbidden in a generated user unit.
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.installed = self.folder / "weedduet"
        self.installed.write_bytes(CLI.read_bytes())
        self.file = self.folder / "s3.json"
        self.file.touch(mode=0o600)
        self.file.write_text(json.dumps(sample()))
        self.flags = ["--s3-config", str(self.file), "--s3-access", "read-only"]

    def run_cli(self, *opts, ok=True, cli=None):
        if cli is None:
            cli = self.installed
        result = subprocess.run(
            [sys.executable, str(cli), *opts],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotIn("a" * 40, result.stdout + result.stderr)
        self.assertNotIn("Z" * 20, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_loopback_and_no_s3_until_configured(self):
        for mode in ("up", "quadlet"):
            args = [mode, "--dry-run", "--peer", "b"]
            plain = self.run_cli(*args)
            self.assertIn("127.0.0.1:8888:8888", plain)
            self.assertIn("127.0.0.1:18888:18888", plain)
            self.assertNotIn("8333", plain)
            self.assertIn("-s3=false", plain)
            self.run_cli(*args, "--server-arg=-s3=true", ok=False)
            self.run_cli(*args, "--s3-access", "read-write", ok=False)
            self.run_cli(*args, "--publish", "127.0.0.1:8888:8888", "--publish", "8333:8333", ok=False)

    def test_generate_private_native_credentials_never_replace(self):
        keys = []
        for mode in ("read-only", "read-write"):
            target = self.folder / mode
            args = ["s3-config", "--bucket", "orders", "--access", mode, "--out", str(target)]
            out = self.run_cli(*args)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            data = target.read_bytes()
            (ident,) = json.loads(data)["identities"]
            (cred,) = ident["credentials"]
            keys.append(cred["accessKey"])
            self.assertNotIn(cred["accessKey"], out)
            self.assertNotIn(cred["secretKey"], out)
            self.assertCountEqual(
                ident["actions"], sample(write=mode == "read-write")["identities"][0]["actions"]
            )
            self.run_cli(*args, ok=False)
            self.assertEqual(target.read_bytes(), data)
            self.run_cli("s3-check", "--s3-config", str(target), "--s3-access", mode)
        self.assertNotEqual(*keys)

    def test_reject_wildcards_and_nonportable_bucket_names_without_creating_a_file(self):
        for bucket in ("a", "A.B", "logs*", "logs/secret", "one:Admin", "a" * 64, "123.4.5.6", "secret-"):
            p = self.folder / "generated"
            self.run_cli(
                "s3-config", "--access", "read-only", "--bucket", bucket, "--out", str(p), ok=False
            )
            self.assertFalse(p.exists())

    def test_input_must_be_private_and_regular(self):
        validate = tool["s3_policy"]
        validate(str(self.file), "read-only")
        for perm in (0o644, 0o640, 0o700):
            self.file.chmod(perm)
            with self.assertRaises(SystemExit):
                validate(str(self.file), "read-only")
        self.file.chmod(0o600)
        link = self.folder / "link"
        link.symlink_to(self.file)
        fifo = self.folder / "fifo"
        os.mkfifo(fifo, 0o600)
        for path in (link, self.folder, self.folder / "missing", fifo):
            with self.assertRaises(SystemExit):
                validate(str(path), "read-only")
        hard = self.folder / "second"
        os.link(self.file, hard)
        with self.assertRaises(SystemExit):
            validate(str(hard), "read-only")

    def test_parser_distinguishes_roles_and_rejects_extra_authority(self):
        validate = tool["s3_policy"]
        for patch in (
            dict(name="anonymous"),
            dict(name="AnOnYmOuS"),
            dict(credentials=[]),
            dict(credentials=[{"accessKey": "short", "secretKey": "short"}]),
            dict(actions=["Read:orders", "List:other"]),
            dict(actions=["Read:orders", "List:orders", "Admin"]),
            dict(actions=["Read:*", "List:*"]),
            dict(actions=["Read", "List"]),
            dict(actions=["Read:orders", "List:orders", "Write:orders"]),
            dict(actions=["Read:orders", "List:orders", "List:orders"]),
            dict(actions=[[], None]),
            dict(actions=[]),
            dict(account="admin"),
        ):
            obj = sample()
            obj["identities"][0].update(patch)
            self.file.write_text(json.dumps(obj))
            with self.subTest(patch=patch), self.assertRaises(SystemExit):
                validate(str(self.file), "read-only")
        self.file.write_text(json.dumps(sample()))
        with self.assertRaises(SystemExit):
            validate(str(self.file), "read-write")

    def test_malformed_duplicate_keys_and_empty_auth_never_start(self):
        validate = tool["s3_policy"]
        good = json.dumps(sample()).encode()
        for data in (
            b"[]",
            b"null",
            b"{}",
            b'{"identities":[]}',
            b" " * 70000 + good,
            b"\xff",
            b"[" * 5000,
            good.replace(b'"identities":', b'"identities":[],"identities":'),
            good.replace(b'"actions":', b'"actions":["Admin"],"actions":'),
            json.dumps(dict(identities=sample()["identities"] * 2)).encode(),
            json.dumps(dict(sample(), accounts=[])).encode(),
        ):
            self.file.write_bytes(data)
            with self.assertRaises(SystemExit):
                validate(str(self.file), "read-only")

    def test_preview_mounts_only_server_and_quadlet_binds_policy_digest(self):
        for mode in ("up", "quadlet"):
            out = self.run_cli(mode, "--peer", "b", "--dry-run", *self.flags)
            first, second = (
                out.split("# weedduet-sync.container") if mode == "quadlet" else out.splitlines()
            )
            self.assertIn("127.0.0.1:8333:8333", first)
            self.assertIn(":/etc/weedduet/s3.json:ro", first)
            self.assertIn("-s3.config=/etc/weedduet/s3.json", first)
            self.assertNotIn("s3.json", second)
            if mode == "quadlet":
                self.assertIn(str(self.installed.resolve()) + " s3-check", first)
                self.assertIn("ExecStartPre=", first)
                self.assertIn("ExecStartPost=", first)
                self.assertIn(hashlib.sha256(self.file.read_bytes()).hexdigest(), first)
            else:
                self.assertIn("--restart no", first)
            self.assertIn("--stop-timeout=60" if mode == "quadlet" else "--stop-timeout 60", first)

    def test_quadlet_refuses_an_unsafe_script_path(self):
        for name in ("two words", "percent%n", "two\nlines"):
            cli = self.folder / name
            cli.write_bytes(CLI.read_bytes())
            with self.subTest(name=name):
                out = self.run_cli("quadlet", "--peer", "b", "--dry-run", *self.flags, cli=cli, ok=False)
                self.assertEqual(out, "")

    def test_reject_ambiguous_endpoint_untrusted_options_and_changed_config(self):
        cmd = ["up", "--peer", "b", "--dry-run", *self.flags]
        bind = ["--publish", "127.0.0.1:8888:8888"]
        self.run_cli(*cmd, *bind, "--publish", "172.22.1.1:38123:8333")
        for extra in (
            ["--server-arg=-s3.config=/tmp/test"],
            ["--network", "host"],
            ["--ip", "localhost -s3=false"],
            ["--publish", "0.0.0.0:8333:8333"],
            bind,
            bind + ["--publish", "8333:8333"],
            bind + ["--publish", "8.8.8.8:8333:8333"],
            bind + ["--publish", "127.0.0.1:8333:8333", "--publish", "127.0.0.1:9000:8333"],
        ):
            self.run_cli(*cmd, *extra, ok=False)
        old = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.file.write_text(self.file.read_text() + "\n")
        self.run_cli("s3-check", *self.flags, "--expect-sha256", old, ok=False)

    def test_allow_named_networks_with_a_fixed_private_address(self):
        cmd = ["up", "--peer", "b", "--dry-run", *self.flags, "--network", "lan", "--network"]
        for net in ("name=link,ip=10.99.0.11", "link:ip=10.99.0.11", "link"):
            self.run_cli(*cmd, net)
        for net in ("name=host,ip=10.99.0.11", "host:ip=10.99.0.11", "link:ip=999.9.9.9", "name=host"):
            self.run_cli(*cmd, net, ok=False)

    def test_reject_ambiguous_authority_and_credential_mounts(self):
        for mode in ("up", "quadlet"):
            cmd = [mode, "--peer", "b", "--dry-run", *self.flags]
            for extra in (
                ["--s3-config", str(self.file)],
                ["--s3-access", "read-only"],
                ["--data", str(self.folder)],
                ["--data", str(self.folder) + "/../" + self.folder.name],
                ["--data", "data:/etc/weedduet"],
                ["--network", "container:unrelated"],
                ["--network", "host "],
            ):
                with self.subTest(mode=mode, flags=extra):
                    self.run_cli(*cmd, *extra, ok=False)
        alt = self.folder / "out"
        self.run_cli(
            "s3-config",
            "--access",
            "read-only",
            "--access",
            "read-write",
            "--bucket",
            "orders",
            "--out",
            str(alt),
            ok=False,
        )
        self.assertFalse(alt.exists())
        self.run_cli("s3-check", *self.flags, "--s3-access=read-only", ok=False)

    def test_failed_s3_start_never_launches_sync_or_stops_a_different_server(self):
        cid = "d" * 64
        up = tool["cmd_up"]
        original = self.file.read_bytes()
        args = argparse.Namespace(
            name="node",
            runtime="podman",
            dry_run=False,
            peer="b",
            publish=None,
            s3_config=str(self.file),
            s3_access="read-only",
            policy_digest=hashlib.sha256(original).hexdigest(),
        )
        for scenario in ("allowed", "replaced", "invalid", "unknown-id"):
            self.file.write_bytes(original)

            def probe(*_, scenario=scenario):
                if scenario == "replaced":
                    self.file.write_bytes(original + b"\n")
                if scenario == "invalid":
                    self.file.write_text("{}")
                return scenario != "allowed"

            end = mock.Mock()
            runner = mock.Mock(
                return_value=mock.Mock(
                    returncode=0, stdout="unknown" if scenario == "unknown-id" else cid
                )
            )
            with (
                self.subTest(scenario=scenario),
                mock.patch.dict(
                    up.__globals__,
                    run_cmds=lambda args: (["server"], ["sync"]),
                    need_runtime=mock.Mock(),
                    gateway_ready=probe,
                    stop_container=end,
                    call=mock.Mock(return_value=(200, b"")),
                ),
                mock.patch.object(subprocess, "run", runner),
                self.assertRaises(SystemExit),
            ):
                up(args)
            self.assertEqual(runner.call_count, 1)
            if scenario != "unknown-id":
                end.assert_called_once_with("podman", "node", 60, expected_id=cid)
            else:
                end.assert_not_called()

    def test_startup_does_not_remove_a_replacement_container(self):
        info = dict(
            Id="b" * 64,
            Name="/node",
            Config=dict(Cmd=["server", "-dir=/data"]),
            Mounts=[dict(Destination="/data")],
            State=dict(Status="running"),
        )
        with mock.patch.object(
            subprocess, "run", return_value=mock.Mock(returncode=0, stdout=json.dumps([info]).encode())
        ) as run:
            with self.assertRaises(SystemExit):
                tool["stop_container"]("docker", "node", 30, expected_id="a" * 64)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args[0][0], ["docker", "container", "inspect", "node"])

    def test_probe_requires_the_s3_denial_and_does_not_follow_redirects(self):
        check = tool["anonymous_denied"]
        for code, data, expected in (
            (403, b"<Error><Code>AccessDenied</Code></Error>", True),
            (403, b"unrelated proxy", False),
            (301, b"", False),
            (200, b"ok", False),
            (404, b"", False),
        ):
            reply = mock.Mock(status=code)
            reply.read.return_value = data
            client = mock.Mock()
            client.getresponse.return_value = reply
            with mock.patch("http.client.HTTPConnection", return_value=client):
                self.assertEqual(check("127.0.0.1", 8333), expected)
                client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
