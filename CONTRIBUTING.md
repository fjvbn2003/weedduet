# Contributing

Bug reports with a reproducing scenario are the most useful contribution.

- The CLI is one Python file, standard library only (Python 3.6+). Keep it
  that way: the target is a server where nothing can be installed.
- Every behaviour claimed in the README has a check in `test/scenarios.sh`.
  A change in behaviour comes with a change to a scenario.
- Run the scenarios before sending a pull request:

  ```sh
  make lint                                      # syntax; shellcheck if it is installed
  make unit                 # offline checks and guard regressions, no containers
  test/scenarios.sh                              # all scenarios; Podman, or Docker where there is no Podman
  WEEDDUET_RUNTIME=docker test/scenarios.sh t01  # Docker, one scenario
  ```

  They start two SeaweedFS nodes (four containers) on the local machine. The
  image must already be there (`podman pull docker.io/chrislusf/seaweedfs:3.85`);
  a full run took about six minutes on the two test hosts (336 to 380 s).
- A run prints the versions it tested (tool, runtime, host, image id and
  digest, SeaweedFS) at the top. If you add a row to "Tested with" in the
  README, add the log to `test/results/` and remove host names, user names
  and addresses from it first.
- Changes go into `CHANGELOG.md` under "Unreleased".
- Numbers in the documentation are measured, and say where. Do not add a
  number that was not measured.
