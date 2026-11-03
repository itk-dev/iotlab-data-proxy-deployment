# Migration

We use a script, `iotlab-data-proxy-deployment-scorpio`, to load data into the Scorpio database.

First, build the script:

```shell name=build
task --taskfile scripts/Taskfile.yml build --force
```

```shell name=do-struff
./scripts/iotlab-data-proxy-deployment-scorpio reset-tables --table contexts
./scripts/iotlab-data-proxy-deployment-scorpio extract-data ./dumps/scorpio-tenant-aarhus-kommune-db-full.dump --table=contexts | ./scripts/iotlab-data-proxy-deployment-scorpio import-data
./scripts/iotlab-data-proxy-deployment-scorpio extract-data ./dumps/scorpio-tenant-aarhus-kommune-db-full.dump --table=entity | ./scripts/iotlab-data-proxy-deployment-scorpio import-data --show-tables-summary
```

```shell name=show-contexts
docker compose --project-name iotlab-data-proxy-deployment-scorpio exec --no-TTY scorpio-db bash -c 'psql --dbname "$SCORPIO_POSTGRES_DATABASE" --username "$SCORPIO_POSTGRES_USERNAME"' <<'SQL'
\x
SELECT * FROM contexts
SQL
```

```shell name=show-entity
docker compose --project-name iotlab-data-proxy-deployment-scorpio exec --no-TTY scorpio-db bash -c 'psql --dbname "$SCORPIO_POSTGRES_DATABASE" --username "$SCORPIO_POSTGRES_USERNAME"' <<'SQL'
\x
SELECT * FROM entity
SQL
```

```shell
task scorpio:migrate:database:reset --yes

./scorpio/scripts/generate-data-only-dump scorpio/dumps/scorpio-tenant-aarhus-kommune-db-full.dump > scorpio/dumps/scorpio-tenant-aarhus-kommune-db-full-data-only.sql
./scorpio/scripts/import-data < scorpio/dumps/scorpio-tenant-aarhus-kommune-db-full-data-only.sql

task scorpio:migrate:database:show-tables
```

---

How to migrate (import) data from existing database to our setup.

Data has been dumped with a command like

``` shell
/usr/bin/pg_dump --host scorpio-pg-rw.persistence --port 5432 --username postgres --dbname ngb1355377970 --format custom --no-password --no-owner --no-privileges --file /data/dumps/scorpio-tenant-aarhus-kommune-db-ngb1355377970-structure-20260929-133843.dump --schema-only --compress zstd:9
```

## Restoring the Scorpio database

Migration tasks are defined in [`Taskfile.migrate.yml`](Taskfile.migrate.yml) (which is included from
[`Taskfile.yml`](Taskfile.yml)). When the migrations has been sucessfully completed, the `Taskfile.migrate.yml` file can
be deleted.

Database dumps must exist in the [`dumps`](./dumps/) folder and we assume that a full database dump exists in that
folder under the name `scorpio-tenant-aarhus-kommune-db-full.dump`.

Restart database with additional volumes:

```shell
task scorpio:migrate:compose -- up --detach
```

Restore data by running

```shell
task scorpio:migrate:database:restore
```

Run

```shell
task scorpio:migrate:database:show-tables
```

to inspect the result.

---

> [!NOTE]
> This section contains notes taken during development of the migration procedure.

The source database runs `16.4 (Debian 16.4-1.pgdg110+2)`.

<https://www.postgresql.org/docs/current/app-pgrestore.html>

Stop Scorpio and clear the database:

```shell name=scorpio-database-reset
# Stop all Scorpio containers
task scorpio:compose -- down --volumes
echo "Wait a little for things to fall into place …"
sleep 2
# Remove database files
rm -fr .docker/data/scorpio/db/
mkdir -p .docker/data/scorpio/db/
# Start only the database container
# task scorpio:compose -- up scorpio-db
task scorpio:compose -- up --wait --detach
task scorpio:compose -- stop scorpio
```

> [!NOTE]
> We wrap `pg_restore` in `bash -c` to be able to use environment variables set in the container.

``` shell name=scorpio-database-structure-restore
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose' < dumps/scorpio-tenant-aarhus-kommune-db-structure.dump
```

``` shell name=scorpio-database-structure-dump-show
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --file -' < dumps/scorpio-tenant-aarhus-kommune-db-structure.dump
```

``` shell name=scorpio-database-structure-dump-list
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --file - --list' < dumps/scorpio-tenant-aarhus-kommune-db-structure.dump
```

``` shell name=scorpio-database-structure-inspect
task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "\\dt"'
```

``` shell name=scorpio-database-data-restore
# task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose' < dumps/scorpio-tenant-aarhus-kommune-db-full.dump
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose' < dumps/scorpio-tenant-aarhus-kommune-db-full.dump
```

``` shell name=scorpio-database-data-restore-without-temporalentityattrinstance
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore  --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose --use-list <(pg_restore --list /dumps/scorpio-tenant-aarhus-kommune-db-full.dump | grep -v " TABLE DATA public temporalentityattrinstance ")' < dumps/scorpio-tenant-aarhus-kommune-db-full.dump
```

``` shell name=scorpio-database-data-dump-show
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --file -' < dumps/scorpio-tenant-aarhus-kommune-db-full.dump
```

``` shell name=scorpio-database-data-dump-list
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'pg_restore --file - --list' < dumps/scorpio-tenant-aarhus-kommune-db-full.dump
```

``` shell name=scorpio-database-data-inspect
# https://stackoverflow.com/a/2611745
task scorpio:compose -- exec --no-TTY scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER"' <<'SQL'
WITH    tbl AS (
 SELECT Table_Schema, Table_Name
 FROM   information_schema.Tables
 WHERE  Table_Name NOT LIKE 'pg_%'
        AND Table_Schema IN ('public')
)
SELECT  Table_Schema AS Schema_Name
,       Table_Name
,       (xpath('/row/c/text()', query_to_xml(format(
          'SELECT count(*) AS c FROM %I.%I', Table_Schema, Table_Name
        ), FALSE, TRUE, '')))[1]::text::int AS Records_Count
FROM    tbl
ORDER   BY Records_Count DESC;
SQL
```

``` shell name=scorpio-database-cli
task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER"'
```

``` shell
task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "SELECT VERSION(), PostGIS_Version();"'
```

### Remove `public.temporalentityattrinstance` from the dump

<https://stackoverflow.com/questions/37038193/exclude-table-during-pg-restore>

## Dumping the Scorpio database

<https://www.postgresql.org/docs/current/app-pgdump.html>

``` shell name=scorpio-database-dump-structure
task scorpio:compose -- exec scorpio-db bash -c 'pg_dump --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --format custom --no-password --no-owner --no-privileges --schema-only --compress zstd:9' > dumps/scorpio-db-local-structure.dump
```

---

Restore with

`psql`

`pg_restore`

``` shell
> task scorpio:compose -- exec scorpio-db psql ngb ngb --file /dumps/scorpio-tenant-aarhus-kommune-db-ngb1355377970-structure-20260929-132412.dump
task: [compose] docker compose --env-file scorpio/.env --file scorpio/docker-compose.yml --project-directory .  exec scorpio-db psql ngb ngb --file /dumps/scorpio-tenant-aarhus-kommune-db-ngb1355377970-structure-20260929-132412.dump
The input is a PostgreSQL custom-format dump.
Use the pg_restore command-line client to restore this dump to a database.
```

``` shell name=scorpio-restore-db-I
task tear-down --yes
task scorpio:compose -- up scorpio-db
```

``` shell name=scorpio-restore-db-II
# task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "DROP DATABASE IF EXISTS $POSTGRES_DB"'
# task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "\\dt"'

# task scorpio:compose -- exec scorpio-db bash -c 'pg_restore /dumps/scorpio-tenant-aarhus-kommune-db-ngb1355377970-structure-20260929-132412.dump --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose'
task scorpio:compose -- exec scorpio-db bash -c 'pg_restore --data-only /dumps/scorpio-tenant-aarhus-kommune-db-ngb1355377970-full-20260921-004952.dump --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --verbose'

task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "\\dt"'
task scorpio:compose -- exec scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --command "SELECT * FROM entity"'
```
