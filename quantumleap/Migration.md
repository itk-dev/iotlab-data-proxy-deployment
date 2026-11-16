# Migration

We use a script, `iotlab-data-proxy-deployment-quantumleap`, to load data into the QuantumLeap database.

First, build the script:

```shell name=build
task --taskfile scripts/Taskfile.yml build --force
```

Assuming we have extracted a dump into `dumps/quantumleap-mtaarhus-kommune-data-20260929-135332` (see [Dumps](#dumps)
for details) we can create the schema in the QuantumLeap database by running

```shell name=create-schema
cat dumps/quantumleap-mtaarhus-kommune-data-20260929-135332/schema.sql \
  | grep --invert-match 'SELECT pg_catalog.set_config' \
  | grep --invert-match '_timescaledb_functions' \
  | grep --invert-match 'CREATE SCHEMA "mtaarhus-kommune";' \
  | sed -E 's/"mtaarhus-kommune"\.//g' \
  | sed -E 's/"(ix_)?mtaarhus-kommune/"\1public/g' \
  | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data
```

Some notes for this incantation:

1. We exclude `pg_catalog.set_config`
2. We ignore `_timescaledb_functions` (Where are they? Where do they come from? `ERROR: function
   _timescaledb_functions.insert_blocker() does not exist`?!)
3. We don't create the `mtaarhus-kommune` schema and
4. Rewrite `mtaarhus-kommune` to `public`

> [!NOTE]
> The `./scripts/iotlab-data-proxy-deployment-quantumleap import-data` command reads its input and sends it unaltered to
> the Postgres database.

Import data by running

```shell name=import-csv substitutions="«table»: no-such-table"
./scripts/iotlab-data-proxy-deployment-quantumleap reset-tables --table «table»

cat dumps/quantumleap-mtaarhus-kommune-data-20260929-135332/data/«table».csv \
  | ./scripts/iotlab-data-proxy-deployment-quantumleap import-csv «table»

echo 'SELECT COUNT(*) FROM "«table»"' \
  | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data
```

(replace `«table»` with a real tablename, e.g. `etaccelerometer-sensor` (cf. `ls dumps/*/data/*.csv`))

## Dumps

``` text
QuantumLeap tenant data export
==============================

data/<table>.csv   one file per table, CSV with a header row
schema.sql         the schema's DDL, from pg_dump --schema-only
manifest.json      per-table row counts and byte sizes

Why CSV and not a pg_dump archive: these tables are TimescaleDB hypertables.
Their rows live in chunks under _timescaledb_internal, which is shared by
every tenant, so `pg_dump --schema mt<tenant>` cannot reach them -- it
produces an archive with empty tables and no error. Reading through the
parent table with COPY gets the rows, and keeps the export to this tenant.

To load a table back:

    psql -d <db> -c "\copy \"<schema>\".\"<table>\" FROM 'data/<table>.csv' WITH (FORMAT csv, HEADER)"

schema.sql recreates the tables, but not their hypertable-ness: run
create_hypertable() on each afterwards if the target is TimescaleDB, before
loading the data.
```

```shell name=import-csv substitutions="«table»: no-such-table"
./scripts/iotlab-data-proxy-deployment-quantumleap reset-tables --table «table»

cat dumps/quantumleap-mtaarhus-kommune-data-20260929-135332/data/«table».csv \
  | ./scripts/iotlab-data-proxy-deployment-quantumleap import-csv «table»

echo 'SELECT COUNT(*) FROM "«table»"' \
  | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data
```

<https://www.tigerdata.com/docs/reference/timescaledb/hypertables/create_hypertable>

How do we fill `md_ets_metadata`?

```shell
local_postgres=# SELECT * FROM md_ets_metadata;
 table_name |                                                                                       entity_attrs
------------+------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
 "ettest"   | {"pressure": ["pressure", "Integer"], "entity_id": ["id", "Text"], "time_index": ["time_index", "DateTime"], "entity_type": ["type", "Text"], "temperature": ["temperature", "Integer"]}
(1 row)
```

```shell name=reset-schema
docker compose down
rm -fRv ../.docker/data/quantumleap/timescale
DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose pull
docker compose up --force-recreate
```

```shell name=do-struff
cat dumps/quantumleap-mtaarhus-kommune-data-20260929-135332/schema.sql | grep --invert-match 'SELECT pg_catalog.set_config' | grep --invert-match _timescaledb_functions | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data

cat dumps/quantumleap-mtaarhus-kommune-data-20260929-135332/schema.sql | grep --invert-match 'SELECT pg_catalog.set_config' | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data
# ./scripts/iotlab-data-proxy-deployment-quantumleap reset-tables --table contexts
./scripts/iotlab-data-proxy-deployment-quantumleap extract-data ./dumps/quantumleap-tenant-aarhus-kommune-db-full.dump --table=contexts | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data
./scripts/iotlab-data-proxy-deployment-quantumleap extract-data ./dumps/quantumleap-tenant-aarhus-kommune-db-full.dump --table=entity | ./scripts/iotlab-data-proxy-deployment-quantumleap import-data --show-tables-summary
```

```shell name=show-contexts
docker compose --project-name iotlab-data-proxy-deployment-quantumleap exec --no-TTY quantumleap-db bash -c 'psql --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'SQL'
\x
SELECT * FROM contexts
SQL
```

```shell name=show-entity
docker compose --project-name iotlab-data-proxy-deployment-quantumleap exec --no-TTY quantumleap-db bash -c 'psql --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'SQL'
\x
SELECT * FROM entity
SQL
```

---

* <https://github.com/timescale/timescaledb/issues/2304>
* <https://github.com/timescale/timescaledb-docker/issues/363>
