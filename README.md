# Dronefly Miner

Part of the [Dronefly Project](https://github.com/dronefly-garden), developed and
maintained by the Dronefly Project team.

This library supports fast local taxon name searches against
a database built from iNaturalist DWC-A exports using
[pyinaturalist-convert](https://github.com/pyinat/pyinaturalist-convert).

It is used by [Dronefly bot](https://github.com/dronefly-garden/dronefly)
to support taxon name autocompletion.

By using a local database instead of the iNaturalist API, Dronefly bot
is able to keep up with moderate to heavy demand without exceeding iNat
API rate limits.

## Requirements

- Sufficient disk space for the files, about 30GB total:
    - `~/.local/share/dronefly-miner/*`
        - ~28 GB iNaturalist DWC-A observations
        - ~660 MB iNaturalist DWC-A taxonomy
        - ~770 MB database built from those files
- A build takes under a half hour on a development machine:
    - *System:* Ryzen 7 255, 32GB ram, and nvme ssd
    - *Network:* 1Gbps residential FTH
- A CPU that can run Polars' default runtime (`polars-runtime-32`), which needs AVX2 and
  friends. `dronefly-miner build` checks this before downloading anything and stops with
  the missing features listed, rather than failing part way through a build. The check
  asks in a child process: on an unsupported CPU, importing Polars can itself die on an
  illegal instruction. On a host without the features, install Polars' compatibility
  runtime instead (`polars[rtcompat]`), or build the database on another machine and copy
  `taxa.db` across.

## Build the database

1. Install uv from https://docs.astral.sh/uv
2. Perform an initial build of the database with:
```
uvx dronefly-miner build
```
   (From a Dronefly workspace checkout with the unreleased 0.7 code, run it in the shared
   virtualenv instead: `../dronefly/setup.sh miner build`.)

Confirm that the build is successful and restart the bot to
test autocompletion with `/taxon show`. Upon first use, the
results may be empty. Once the database connection is
primed, autocompletions should be fairly quick.

## Schedule database updates

In order to update the database as soon as iNaturalist
publishes new DWC-A archives of either the taxonomy or
GBIF observations data sets, schedule nightly runs
of `dronefly-miner build`. Archives won't be downloaded
unless newer versions are available, and the database
build will be skipped if nothing was downloaded and the
database exists.

## Example scheduled build

Dronefly bot runs from the `redbot` account. Dronefly-miner
builds run on the same account daily at 1 am local time at
reduced priority (`Nice=19`) to minimize impact on other processes.
The Dronefly fleet runs them from a systemd timer, whose units live in
`dronefly-bots/systemd/`:

```sh
$ sudo cp /home/redbot/dronefly-bots/systemd/dronefly-miner.service \
          /home/redbot/dronefly-bots/systemd/dronefly-miner.timer /etc/systemd/system/
$ sudo systemctl daemon-reload
$ sudo systemctl enable --now dronefly-miner.timer
$ systemctl list-timers dronefly-miner.timer
```

The unit runs `uv run --directory /home/redbot/dronefly-monorepo dronefly-miner build`
and logs to the journal (`journalctl -u dronefly-miner`) instead of a `build.log`. Each
bot instance that loads `inatcog` reads its own copy of the database when one exists
(`taxa-<Instance>.db` beside `taxa.db`, falling back to the master) and reloads it when
the file changes, so the fleet's unit finishes with
`ExecStartPost=/home/redbot/dronefly-bots/bin/refresh_taxa_db_copies` to refresh those
copies from the new master. A standalone host without the fleet checkout can run
`scripts/dronefly-miner.sh` from cron instead (set `DRONEFLY_MONOREPO` if the monorepo is
not at `~/dronefly-monorepo`; it also copies the master DB over any `taxa-<Instance>.db`
copies).
