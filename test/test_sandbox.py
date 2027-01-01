"""Exercise the actual shell entry points without touching a real runtime."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = "weedduet"
PREFIX = "wd"


class SandboxTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ["test", "bin"]:
            shutil.copytree(ROOT / name, self.root / name)
        shutil.copyfile(ROOT / "Makefile", self.root / "Makefile")
        self.log = self.root / "calls"
        self.log.touch()
        self.work = self.root / ".work"
        self.sentinel = self.work / "conf-a" / "foreign"
        self.sentinel.parent.mkdir(parents=True)
        self.sentinel.write_text("untouched")
        (self.work / "secret").write_text("unrelated")
        for name in ("docker", "podman"):
            fake = self.root / name
            fake.write_text('#!/bin/sh\necho "$*" >> "$LOG"\n')
            fake.chmod(0o700)

    def call(self, *args, **env):
        settings = {
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.root),
            "LOG": str(self.log),
            TOOL.upper() + "_TEST_DIR": str(self.work),
            TOOL.upper() + "_RUNTIME": "docker",
            **env,
        }
        return subprocess.run(
            args, cwd=self.root, env=settings, text=True, capture_output=True, timeout=30
        )

    def preserved(self):
        self.assertEqual(self.sentinel.read_text(), "untouched")
        self.assertEqual((self.work / "secret").read_text(), "unrelated")

    def new(self):
        result = self.call("bash", "-uc", '. test/lib.sh; echo "$WORK"', KEEP="1", RIG="foreign")
        self.assertEqual(result.returncode, 0, result.stderr)
        directory = Path(result.stdout.strip())
        self.assertEqual(directory.parent, self.work)
        self.assertRegex(directory.name, "^" + PREFIX + "-[a-f0-9]{24}$")
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        return directory

    def test_scenario_selection_is_checked_before_allocating_a_sandbox(self):
        lib = self.root / "test/lib.sh"
        lib.write_text("exit 78\n")
        for name in ("", "t99", "t01 t02", "*", "true", "node_up"):
            result = self.call("bash", "test/scenarios.sh", "t01", name)
            self.assertEqual(result.returncode, 2, (name, result.stderr))
            self.assertIn("unknown scenario", result.stderr)
        self.assertEqual(self.call("bash", "test/scenarios.sh", "t01").returncode, 78)
        self.assertEqual(self.log.read_text(), "")

    def test_address_peers_match_the_reserved_link_even_when_dns_is_unavailable(self):
        # Mirrors the static private network in the two-host quick start.
        for runtime in ("docker", "podman"):
            self.log.write_text("")
            run = self.call(
                "bash", "-uc", '. test/lib.sh; setup_networks && node_opts a && node_opts b',
                WEEDDUET_RUNTIME=runtime,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn("network inspect", self.log.read_text())
            a, b = run.stdout.splitlines()[:2]
            self.assertIn("--peer 10.99.0.12 ", a)
            self.assertIn("ip=10.99.0.11 ", a)
            self.assertIn("--peer 10.99.0.11 ", b)
            self.assertIn("ip=10.99.0.12 ", b)
        self.preserved()

    def test_name_exercise_has_one_resolver_for_the_link_and_cannot_choose_a_third_endpoint(self):
        podman = self.root / "podman"
        podman.write_text(
            '#!/bin/sh\necho "$*" >> "$LOG"\n'
            'if [ "$1 $2" = "network inspect" ]; then echo true; fi\n'
        )
        run = self.call(
            "bash", "-uc", '. test/lib.sh; setup_networks && node_opts a && node_opts b',
            WEEDDUET_RUNTIME="podman", WEEDDUET_TEST_PEERS="dns",
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(len(run.stdout.splitlines()), 2)
        for line, peer in zip(run.stdout.splitlines(), ("b", "a")):
            self.assertRegex(line, rf"--peer wd-[0-9a-f]{{24}}-{peer} ")
        self.assertEqual(self.log.read_text().count("--disable-dns"), 2)
        self.log.write_text("")
        run = self.call("bash", "-uc", ". test/lib.sh; setup_networks", WEEDDUET_TEST_PEERS="outside")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self.log.read_text(), "")
        self.preserved()

    def test_link_requires_dns_on_podman_before_starting_a_server(self):
        podman = self.root / "podman"
        podman.write_text(
            '#!/bin/sh\necho "$*" >> "$LOG"\n'
            'if [ "$1 $2" = "network inspect" ]; then echo "$DNS"; exit "$RC"; fi\n'
        )
        for value, rc, ok in (("true", 0, True), ("false", 0, False), ("", 0, False), ("true", 1, False)):
            with self.subTest(value=value, rc=rc):
                self.log.write_text("")
                result = self.call(
                    "bash", "-uc", ". test/lib.sh; setup_networks", WEEDDUET_RUNTIME="podman",
                    WEEDDUET_TEST_PEERS="dns", DNS=value, RC=str(rc)
                )
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                self.assertIn("network inspect", self.log.read_text())
                if not ok:
                    self.assertIn("DNS", result.stderr)
                    self.assertNotIn("lan-a", self.log.read_text())
        self.log.write_text("")
        self.assertEqual(self.call("bash", "-uc", ". test/lib.sh; setup_networks").returncode, 0)
        self.assertNotIn("network inspect", self.log.read_text())
        self.preserved()

    def test_planned_stop_checks_the_server_exit_and_keeps_the_full_grace_period(self):
        fake = (
            '#!/bin/sh\necho "$*" >> "$LOG"\n'
            'if [ "$1" = stop ]; then exit "$STOP"; fi\n'
            'if [ "$1" = inspect ]; then echo "$RESULT"; exit "$INSPECT"; fi\n'
        )
        for runtime in ("docker", "podman"):
            (self.root / runtime).write_text(fake)
            for result, stop, inspect, ok in (
                ("exited 0 false", 0, 0, True), ("stopped 0 false", 0, 0, True),
                ("exited 137 false", 0, 0, False), ("exited 0 true", 0, 0, False),
                ("running 0 false", 0, 0, False), ("exited 0 false", 0, 1, False),
                ("exited 0 false", 1, 0, False), ("", 0, 0, False),
            ):
                with self.subTest(runtime=runtime, result=result, stop=stop, inspect=inspect):
                    self.log.write_text("")
                    run = self.call(
                        "bash", "-uc", ". test/lib.sh; stop_server b", WEEDDUET_RUNTIME=runtime,
                        RESULT=result, STOP=str(stop), INSPECT=str(inspect),
                    )
                    self.assertEqual(run.returncode == 0, ok, run.stderr)
                    calls = self.log.read_text()
                    self.assertRegex(calls, r"^stop -t 60 wd-[0-9a-f]{24}-b\n")
                    if not ok:
                        self.assertIn("stop", run.stderr)
        self.preserved()

    def test_wait_forgettable_checks_the_node_and_preview_status_with_or_without_pipefail(self):
        # Run the real polling loop. Offer b2 before b to catch a match on the shared prefix.
        (self.root / "test/lib.sh").write_text(
            """PASS=0; FAIL=0; CT=runtime; W=preview
WORK=$HOME; RIG=local; IMG=image
runtime() { echo mock; }
rig_up() { :; }
rig_down() { :; }
sleep() { :; }
bad() { FAIL=$((FAIL + 1)); }
run_scenario() { if wait_forgettable b; then PASS=1; fi; }
preview() {
  if [[ $1 == version ]]; then return 0; fi
  local node=b rc=$PREVIEW_STATUS
  if [[ ! -s $LOG ]]; then node=b2; rc=1; fi
  echo "$*" >> "$LOG"
  echo "heartbeat file   on A   on B"
  echo "Nothing changed. Run again with --yes to remove the heartbeat file of $node on both filers."
  return "$rc"
}
"""
        )
        for flag in ("+o", "-o"):
            for status in (1, 0, 2):
                with self.subTest(pipefail=flag == "-o", status=status):
                    self.log.write_text("")
                    run = self.call(
                        "bash", flag, "pipefail", "test/scenarios.sh", "t13", PREVIEW_STATUS=str(status)
                    )
                    self.assertEqual(run.returncode, 0 if status == 1 else 1, run.stdout + run.stderr)
                    self.assertEqual(self.log.read_text().splitlines(), ["forget-node b"] * 2)
        self.preserved()

    def test_failed_partition_prints_only_warning_counts_and_stays_failed(self):
        lib = self.root / "test/lib.sh"
        lib.write_text(
            """PASS=0; FAIL=0; CT=mock_logs; W=mock_verify
WORK=$HOME; RIG=local; IMG=image
mock_logs() {
  if [[ $1 == --version ]]; then echo mock; return 0; fi
  echo 'W1215 10:11:12.333333 filer_sink.go:133 replicate entry chunks /t02/b-10.txt: private-payload'
  echo 'W1215 10:11:12.444444 filer_sink.go:133 replicate entry chunks /t02/b-10.txt: private-payload'
  [[ $4 = local-a-sync ]]
}
mock_verify() {
  if [[ $1 == version ]]; then return 0; fi
  echo different;return 1
}
rig_up() { :; }
rig_down() { :; }
bad() { FAIL=$((FAIL + 1)); }
run_scenario() { verify_fixture t02 100 1; }
"""
        )
        result = self.call("bash", "test/scenarios.sh", "t02")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("a-sync distinct t02 paths with recent chunk warnings = 1", result.stdout)
        self.assertIn("b-sync warning count unavailable", result.stdout)
        self.assertIn("0 ok, 1 failed", result.stdout)
        self.assertNotIn("private-payload", result.stdout + result.stderr)
        self.assertNotIn("/t02/b-", result.stdout + result.stderr)
        self.preserved()

    def test_disk_loss_refuses_a_failed_stop_or_unconfirmed_container_removal(self):
        # Model a good read followed by a failed shutdown. Never proceed to a volume removal.
        lib = self.root / "test/lib.sh"
        lib.write_text(
            """PASS=0; FAIL=0; CT=runtime; W=tool
WORK=$HOME; RIG=local; IMG=image
runtime() {
  echo "$*" >> "$LOG"
  case "$1 $2" in
    "inspect -f") echo anonymous ;;
    "container inspect") return 0 ;;
    "volume inspect") [[ "$3" == local-b-data ]] ;;
    "volume rm") return 1 ;;
  esac
}
tool() {
  if [[ $1 == verify ]]; then echo '{"files_a":2,"tree_sha256":"digest"}'; fi
  if [[ $1 == down ]]; then return "$DOWN"; fi
  return 0
}
rig_up() { :; }
rig_down() { :; }
bad() { FAIL=$((FAIL + 1)); }
node_up() { echo recreate >> "$LOG";return 1; }
ms() { echo 0; }
wait_http() { :; }
put() { :; }
wait_eq() { return 1; }
ok() { PASS=$((PASS + 1)); }
run_scenario() { t06 || :; }
"""
        )
        for status in (0, 1):
            with self.subTest(down=status):
                self.log.write_text("")
                result = self.call("bash", "test/scenarios.sh", "t06", DOWN=str(status))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("inspect -f", self.log.read_text())
                self.assertNotIn("volume rm", self.log.read_text())
                self.assertNotIn("recreate", self.log.read_text())
                self.assertIn("1 failed", result.stdout)
                self.preserved()

    def test_partial_transfer_accepts_only_new_test_pairs(self):
        (self.root / "test/lib.sh").write_text("exit 78\n")
        cmd = ("bash", "test/partial-transfer.sh")
        for args in [
            ("--copy",),
            ("--apply",),
            ("--copy-fixture", "another"),
            ("--a", "https://example.org"),
        ]:
            self.assertEqual(self.call(*cmd, *args).returncode, 2)
        for extra in [
            {"WEEDDUET_TEST_PORT_A": "1/other"},
            {"WEEDDUET_TEST_PORT_B": "65536"},
            {"WEEDDUET_TEST_PORT_B": "00000"},
            {"WEEDDUET_TEST_PORT_B": "18888"},
            {"WEEDDUET_SYNC_EXTRA": "--peer not-this-pair"},
        ]:
            self.assertEqual(self.call(*cmd, "--copy-fixture", **extra).returncode, 2, extra)
        self.assertEqual(self.call(*cmd).returncode, 78)
        self.assertEqual(self.call(*cmd, "--copy-fixture").returncode, 78)
        self.assertFalse(self.log.read_text())
        self.preserved()

    def test_incomplete_scenarios_are_counted_as_failures(self):
        result = self.call("bash", "-uc", """
. test/lib.sh
no_checks() { return 0; }
partial() { ok "one"; return 1; }
failing() { bad "failure"; return 1; }
run_scenario no_checks
run_scenario partial
run_scenario failing
[ "$FAIL" = 3 ] && [ "$PASS" = 1 ]
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_plain_make_clean_never_sweeps_the_checkout_or_host(self):
        result = self.call("make", "clean")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.preserved()
        self.assertFalse(self.log.read_text())

    def test_multiple_runs_and_explicit_cleanup(self):
        one, two = self.new(), self.new()
        self.assertNotEqual(one, two)
        (one / "output").symlink_to(self.sentinel)
        result = self.call("make", "clean", RUN=one.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(one.exists())
        self.assertTrue(two.is_dir())
        self.preserved()

    def test_bad_name_missing_marker_and_symlink_are_refused_before_runtime(self):
        fake = PREFIX + "-" + "1" * 24
        dest = self.work / fake
        dest.symlink_to(self.sentinel.parent)
        for name in ("..", ".", "../" + fake, "other", fake):
            self.assertNotEqual(self.call("make", "clean", RUN=name).returncode, 0, name)
        dest.unlink()
        dest.mkdir()
        self.assertNotEqual(self.call("make", "clean", RUN=fake).returncode, 0)
        self.assertFalse(self.log.read_text())
        self.preserved()

    def test_interrupted_run_uses_only_its_private_prefix(self):
        result = self.call("bash", "-uc", '. test/lib.sh; echo "$WORK"; rig_down; exit 23')
        self.assertEqual(result.returncode, 23, result.stderr)
        run = Path(result.stdout.strip())
        self.assertFalse(run.exists())
        self.preserved()
        calls = self.log.read_text()
        self.assertIn(run.name + "-a", calls)
        names = [word for word in calls.split() if word.startswith(PREFIX + "-")]
        self.assertTrue(names)
        self.assertTrue(all(name.startswith(run.name + "-") for name in names))
        self.assertNotIn("volume rm -f", calls)
        self.assertNotIn("network rm -f", calls)

    def test_swapping_directories_invalidates_the_record(self):
        first, second = self.new(), self.new()
        marker = first / ".owner"
        marker.write_bytes((second / ".owner").read_bytes())
        self.assertNotEqual(self.call("make", "clean", RUN=first.name).returncode, 0)
        self.assertFalse(self.log.read_text())
        self.assertTrue(second.exists())

    def test_remove_by_confirmed_container_id_and_ignore_nearby_names(self):
        directory = self.new()
        runtime = self.root / "docker"
        runtime.write_text(
            '#!/bin/sh\necho "$*" >> "$LOG"\n'
            'case "$1 $2" in\n'
            '  "container ls") printf "%s\\n" "$RUN-a" "$RUN-b-extra" "unrelated" ;;\n'
            '  "container inspect") echo "$IDENTITY /$RUN-a" ;;\n'
            '  "volume ls") printf "%s\\n" "$RUN-a-data" "other" ;;\n'
            '  "network ls") printf "%s\\n" "$RUN-link" "$RUN-other" ;;\n'
            "esac\n"
        )
        failed = self.call("make", "clean", RUN=directory.name, IDENTITY="abc")
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("rm ", self.log.read_text())
        self.assertTrue(directory.is_dir())
        cid = "a" * 64
        passed = self.call("make", "clean", RUN=directory.name, IDENTITY=cid)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        commands = self.log.read_text().splitlines()
        self.assertIn("rm -f -v " + cid, commands)
        self.assertIn("volume rm " + directory.name + "-a-data", commands)
        self.assertIn("network rm " + directory.name + "-link", commands)
        self.assertNotIn("extra", self.log.read_text())
        self.assertNotIn("other", self.log.read_text())
        self.assertFalse(directory.exists())
        self.preserved()

    def test_failed_checks_show_the_mismatch_and_keep_the_failure(self):
        result = self.call(
            "bash",
            "-uc",
            """. test/lib.sh
fixture_failure() { echo 'only on A  /t01/moved.txt'; echo 'cannot read B' >&2; return 2; }
check 'final content comparison' fixture_failure
test "$FAIL" = 1 && test "$PASS" = 0""",
            KEEP="1",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FAIL  final content comparison", result.stdout)
        self.assertIn("exit 2", result.stdout)
        self.assertIn("only on A  /t01/moved.txt", result.stdout)
        self.assertIn("cannot read B", result.stdout)
        self.preserved()

    def install_unit(self, collision=False):
        manager = self.root / "systemctl"
        manager.write_text('#!/bin/sh\necho "manager $*" >> "$LOG"\n[ "$2" != cat ]\n')
        manager.chmod(0o700)
        result = self.call(
            "bash",
            "-uc",
            """. test/lib.sh
trap - EXIT
mkdir -p "$WORK/quadlet" "$HOME/.config/containers/systemd"
name="$RIG-b"
echo '[Container]' > "$WORK/quadlet/$name.container"
if [ "$COLLIDE" = 1 ]; then
  echo original > "$HOME/.config/containers/systemd/$name.container"
fi
echo "$WORK"
python3 test/sandbox.py link "$WORK" "$$" "$name"
rc=$?
exit "$rc"
""",
            COLLIDE=str(int(collision)),
            **{TOOL.upper() + "_RUNTIME": "podman"},
        )
        directory = Path(result.stdout.splitlines()[0])
        self.assertEqual(result.returncode, int(collision), result.stderr)
        target = self.root / ".config/containers/systemd" / (directory.name + "-b.container")
        return directory, target

    def test_interrupted_quadlet_is_removed_before_runtime_cleanup(self):
        directory, target = self.install_unit()
        self.assertTrue(target.is_symlink())
        result = self.call("make", "clean", RUN=directory.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.lexists(target))
        log = self.log.read_text()
        self.assertIn(f"manager --user stop {target.stem}.service", log)
        self.assertIn(f"manager --user reset-failed {target.stem}.service", log)
        self.assertIn("manager --user daemon-reload", log)
        self.assertLess(log.index("manager --user stop"), log.index("container ls"))
        self.preserved()

    def test_unloaded_unit_can_be_cleaned_after_generator_failure(self):
        directory, target = self.install_unit()
        manager = self.root / "systemctl"
        manager.write_text(
            '#!/bin/sh\necho "manager $*" >> "$LOG"\ncase "$2" in stop) exit 5;; reset-failed) exit 1;; esac\n'
        )
        result = self.call("make", "clean", RUN=directory.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.lexists(target))
        self.assertNotIn("manager --user reset-failed", self.log.read_text())
        self.preserved()

    def test_inactive_unit_does_not_have_a_failure_to_reset(self):
        directory, target = self.install_unit()
        manager = self.root / "systemctl"
        manager.write_text(
            '#!/bin/sh\necho "manager $*" >> "$LOG"\n'
            'case "$2" in is-failed|reset-failed) exit 1;; esac\n'
        )
        result = self.call("make", "clean", RUN=directory.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.lexists(target))
        self.assertIn(f"manager --user is-failed {target.stem}.service", self.log.read_text())
        self.assertNotIn("reset-failed", self.log.read_text())
        self.preserved()

    def test_existing_unit_is_never_replaced_or_stopped(self):
        directory, target = self.install_unit(collision=True)
        self.assertEqual(self.call("make", "clean", RUN=directory.name).returncode, 0)
        self.assertEqual(target.read_text(), "original\n")
        self.assertNotIn("manager --user stop", self.log.read_text())
        self.preserved()

    def test_replaced_unit_is_never_stopped_or_dereferenced(self):
        directory, target = self.install_unit()
        target.unlink()
        target.symlink_to(self.sentinel)
        result = self.call("make", "clean", RUN=directory.name)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("manager --user stop", self.log.read_text())
        self.assertNotIn("container ls", self.log.read_text())
        self.assertTrue(target.is_symlink())
        self.assertTrue(directory.is_dir())
        self.preserved()

    def test_changed_config_home_cannot_hide_an_active_unit(self):
        directory, target = self.install_unit()
        result = self.call("make", "clean", RUN=directory.name, XDG_CONFIG_HOME=str(self.root / "other"))
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(target.is_symlink())
        self.assertTrue(directory.is_dir())
        self.assertNotIn("container ls", self.log.read_text())
        self.preserved()

    def test_restart_while_original_shell_is_active_is_refused(self):
        command = '. test/lib.sh; make clean RUN="$RIG" >/dev/null 2>&1 && exit 1; test -d "$WORK"'
        result = self.call("bash", "-uc", command, KEEP="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.preserved()


if __name__ == "__main__":
    unittest.main()
