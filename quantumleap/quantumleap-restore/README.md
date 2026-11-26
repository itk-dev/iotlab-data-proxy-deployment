# Restore QuantumLeap data locally

`restore_quantumleap_db.py` recreates a QuantumLeap database from the files that
**Console → Data export** produces, in a local TimescaleDB container. Use it to look at a
tenant's real time-series data, test queries or dashboards against it, or rehearse a migration
without touching the cluster.

Download it from **Console → Data export → Files → QuantumLeap restore tool**
(`quantumleap-restore.zip`, this README included). The source is
`iot-apps/platform-console/src/restore_tools/`, and the console image ships that version, so
the tool always matches the export format of the console that offers it.

## Requirements

- Docker.
- Python 3.10 or newer. The script uses only the standard library, so no venv is needed.
- Optional: the iot-apps local stack's Docker network (`python run_local_stack.py --start db`
  in `iot-apps`). When it exists, the created container joins it so other local-stack
  containers reach it by name; without it the container runs standalone.
- Free disk space of roughly 1.5 × the uncompressed CSV size. A full `mtaarhus-kommune` export
  (16 GB of CSV) became a 25 GB database.

## 1. Get the export files

In the console, open **Data export** (for admins named in `dataVolume.exportUsers`):

| You need | Export to make | File |
|---|---|---|
| A tenant's **data** | Database *QuantumLeap* → *Export tenant data as CSV*: output "One zip" or "One file per table" → **Start data export** | `exports/quantumleap-<schema>-data-<stamp>.zip`, or a folder of `.csv.gz` |
| Only the **structure** of one or more tenants | Database *QuantumLeap*, contents "Structure only" → **Start dump** | `dumps/quantumleap-....dump` |

Download them from the **Files** tab, or copy them out of the pod with the `kubectl cp` command
shown there. Keep the file names: the script recognises QuantumLeap exports by their
`quantumleap-` prefix when it scans a folder.

> Why CSV for data: QuantumLeap's tables are TimescaleDB hypertables, whose rows live in chunks
> shared by all tenants. A `pg_dump` of a tenant schema therefore contains the tables but none of
> their rows. The CSV export reads the rows through the tables and carries them.

## 2. Restore

From the folder the zip was extracted into (in `iot-apps`, the script is at
`platform-console/src/restore_tools/restore_quantumleap_db.py`):

```bash
# Everything QuantumLeap in the downloads folder
python quantumleap-restore/restore_quantumleap_db.py ~/Downloads

# One export
python quantumleap-restore/restore_quantumleap_db.py ~/Downloads/quantumleap-mtaarhus-kommune-data-20260929-135332.zip

# Load newer exports over what is there already
python quantumleap-restore/restore_quantumleap_db.py ~/Downloads --replace

# Into a second database next to the first
python quantumleap-restore/restore_quantumleap_db.py ~/Downloads --database ql_copy
```

On the first run the script starts a container `quantumleap-db` (`timescale/timescaledb-ha:pg17`,
which includes PostGIS) and creates the database. Later runs reuse the container.

A large export takes a while: a whole tenant with tens of millions of rows can take an hour or
more. The script prints each table as it is loaded.

## 3. Use the database

| | |
|---|---|
| From the host | `localhost:5434`, database `quantumleap`, user `postgres`, password `postgres` |
| From other local-stack containers (e.g. a local Grafana), when it joined the network | host `quantumleap-db`, port `5432` |

```bash
docker exec -it quantumleap-db psql -U postgres -d quantumleap
```

```sql
SELECT hypertable_schema, hypertable_name, num_chunks FROM timescaledb_information.hypertables;
SELECT count(*) FROM "mtaarhus-kommune"."etboat-counter";
```

Schemas are named like QuantumLeap names them: `mt<tenant>` (e.g. `mtaarhus-kommune`), one table
per entity type (`et<type>`). Names with hyphens need double quotes in SQL.

## What the script does

- **One source per schema.** Each schema comes from one file only:
  - a CSV export of that schema first, because it has the data; of several, the newest by
    `exported_at`;
  - otherwise the newest dump that contains the schema, by the timestamp in its file name.
  Files that lose are listed as skipped.
- **CSV exports:**
  1. apply `schema.sql`;
  2. turn the tables back into hypertables with the source's time column and chunk interval
     (`hypertable_dimensions` in `manifest.json`; exports made before the console recorded
     them: `time_index`, or else the first timestamp column, in chunks of 7 days);
  3. load each CSV;
  4. load the export's `md_ets_metadata` rows into `public.md_ets_metadata` (creating the
     table if needed, and replacing the rows of that schema). QuantumLeap reads the NGSI
     attribute types from them, and recreates a table it has no row for;
  5. compare each table's row count with `manifest.json`.
- **Dumps:** restored with `pg_restore`, leaving out:
  - the schemas another file provides;
  - TimescaleDB's internal schemas and chunk tables;
  - the source server's event triggers.
  Hypertables are then recreated like for CSV exports.
- **TimescaleDB's `ts_insert_blocker` triggers** are always left out. They block every insert,
  their function differs between TimescaleDB versions, and `create_hypertable()` makes a table a
  hypertable the proper way.
- **Whole-database dumps with data** (not offered by the console today) are restored between
  `timescaledb_pre_restore()` and `timescaledb_post_restore()`.

## Options

| Option | Default | Meaning |
|---|---|---|
| `EXPORT ...` | — | Files (`.zip`, `.dump`), CSV-export folders, or folders to scan for `quantumleap-*` files |
| `--replace` | off | Drop and recreate schemas that already exist in the target. Without it, an existing schema is an error (CSV) or skipped (dump) |
| `--database` | `quantumleap` | Database to restore into; created if missing |
| `--container` | `quantumleap-db` | Target container. Any running PostgreSQL container with TimescaleDB (and PostGIS) works; only `quantumleap-db` is created automatically |
| `--image` | `timescale/timescaledb-ha:pg17` | Image used when creating `quantumleap-db` |
| `--port` | `5434` | Host port of a created container |
| `--user` / `--password` | `postgres` / `postgres` | Database user; the password applies to a created container |
| `--time-column` | as at the source, else `time_index` | Hypertable time column, overriding the export's; falls back to the first timestamp column |
| `--chunk-interval` | as at the source, else `7 days` | Chunk size of recreated hypertables, overriding the export's |

The exit code is 1 when a table failed or a row count differs from the manifest; the summary
at the end names each problem.

## Troubleshooting

| Message | Cause and fix |
|---|---|
| `type "public.geometry" does not exist` / `the tables use PostGIS` | The target has no PostGIS. Use the default image, or one with PostGIS |
| `schema ... exists in the target; use --replace` | Restored before. Add `--replace`, or restore into another `--database` |
| `failed at export: ... out of shared memory` | The table already failed in the console export (a hypertable with many chunks exceeds `max_locks_per_transaction` on the source). Export it again later, or ask for the database setting to be raised |
| `md_ets_metadata ... failed at export` | The console could not read QuantumLeap's metadata table. The data is restored; QuantumLeap recreates the rows on its next write to each table, with attribute types inferred from that write |
| `pg_restore: ... unsupported compression` | A zstd-compressed dump (the console default) needs pg_restore 16+: use a PostgreSQL 16+ image |

## Clean up

```bash
docker exec quantumleap-db psql -U postgres -c 'DROP DATABASE ql_copy WITH (FORCE)'   # one database
docker rm -f quantumleap-db                                                           # everything
```

The exports contain tenant data: delete the downloaded files when you no longer need them.
