#!/usr/bin/env python3
"""Recreate a QuantumLeap database from the console's Data export files.

Purpose: load what Console -> Data export produces into a TimescaleDB, e.g. a local copy of
         a tenant's QuantumLeap data. Understands all three export kinds:
           * CSV export, one zip (data/<table>.csv) or a directory (<table>.csv.gz), each with
             schema.sql and manifest.json. The complete one for QuantumLeap: it carries the
             hypertable rows. Restored as: schema.sql without TimescaleDB's ts_insert_blocker
             triggers -> create_hypertable() for the manifest's hypertables (time column and
             chunk interval from the manifest's hypertable_dimensions; older exports: detected,
             time_index for QuantumLeap) -> COPY each CSV -> the export's md_ets_metadata rows
             into public.md_ets_metadata -> row counts checked against the manifest.
           * pg_dump archive (.dump) of the whole database: pg_restore between
             timescaledb_pre_restore() and timescaledb_post_restore(); needs the source's
             TimescaleDB version.
           * pg_dump archive of one tenant schema: structure, and data of plain tables only
             (pg_dump cannot see hypertable rows). Skipped when a CSV export of the same schema
             is given, which supersedes it.
         From dumps, event triggers are left out: they are the source server's plumbing (prod's
         auto_grant_trigger grants new tables to a role that does not exist locally).
         The archive kind is read with pg_restore -l, so the .status.json sidecar is not
         needed (a browser download does not include it).
Inputs:  EXPORT paths: zip files, CSV-export directories, .dump files, or a directory holding
         any of these (e.g. where they were downloaded; there only files named quantumleap-*).
         Target: --container NAME (a running PostgreSQL+TimescaleDB container), default
         quantumleap-db, which is created from --image when missing -- on the iot-apps local
         stack network when it exists (python run_local_stack.py --start db), else standalone.
Outputs: the database (default quantumleap) with the restored schemas; a per-table report of
         expected vs restored rows; exit code 1 when a table failed or counts differ.
Dependencies: Docker; Python standard library only. psql/pg_restore run inside the container,
         so zstd-compressed dumps (the console default) need a PostgreSQL 16+ image.

Download the files from Console -> Data export -> Files, or with the kubectl cp command shown
there; this script is offered on the same page. Its source is
iot-apps/platform-console/src/restore_tools/. Examples:
    python restore_quantumleap_db.py ~/Downloads/quantumleap-mtaarhus-kommune-data-20261005-101500.zip
    python restore_quantumleap_db.py ~/Downloads/ql-exports --replace
    python restore_quantumleap_db.py dump.dump --container my-timescale --database ql_copy
"""

import argparse
import gzip
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

NETWORK = "local-stack"     # iot-apps run_local_stack.py
# The -ha image: QuantumLeap's tables need PostGIS (location geometry), which the plain
# timescale/timescaledb image does not include
DEFAULT_IMAGE = "timescale/timescaledb-ha:pg17"
LABEL = "kmd.quantumleap-restore"
COPY_CHUNK = 1024 * 1024
# QuantumLeap's defaults, for exports whose manifest has no hypertable_dimensions
DEFAULT_TIME_COLUMN = "time_index"
DEFAULT_CHUNK_INTERVAL = "7 days"
# QuantumLeap's table registry, one row per entity table of every tenant. Created as
# QuantumLeap's Timescale backend creates it, for a target QuantumLeap has never run against.
METADATA_TABLE = "md_ets_metadata"
METADATA_DDL = (f"CREATE TABLE IF NOT EXISTS public.{METADATA_TABLE} "
                "(table_name text PRIMARY KEY, entity_attrs jsonb)")


class RestoreError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- target

class Target:
    """A PostgreSQL database inside a Docker container; SQL runs through docker exec psql."""

    def __init__(self, container, database, user):
        self.container, self.database, self.user = container, database, user

    def _psql(self, database=None):
        return ["docker", "exec", "-i", self.container, "psql", "-U", self.user,
                "-d", database or self.database, "-v", "ON_ERROR_STOP=1", "-X", "-q"]

    def sql(self, statement, database=None):
        result = subprocess.run(self._psql(database) + ["-At", "-c", statement],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise RestoreError(result.stderr.strip() or result.stdout.strip())
        return result.stdout.strip()

    def script(self, text, database=None):
        result = subprocess.run(self._psql(database) + ["-f", "-"], input=text,
                                capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RestoreError(result.stderr.strip()[-2000:])

    def copy_in(self, table_sql, stream):
        """COPY table FROM STDIN, fed from a binary stream."""
        process = subprocess.Popen(
            self._psql() + ["-c", f"COPY {table_sql} FROM STDIN WITH (FORMAT csv, HEADER)"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            while chunk := stream.read(COPY_CHUNK):
                process.stdin.write(chunk)
            process.stdin.close()
        except BrokenPipeError:
            pass
        _out, err = process.communicate()
        if process.returncode != 0:
            raise RestoreError(err.decode("utf-8", "replace").strip()[-1000:])

    def ensure_database(self):
        exists = self.sql(f"SELECT 1 FROM pg_database WHERE datname = {literal(self.database)}",
                          database="postgres")
        if exists != "1":
            self.sql(f"CREATE DATABASE {ident(self.database)}", database="postgres")
            print(f"[db]      created database {self.database}")
        self.sql("CREATE EXTENSION IF NOT EXISTS timescaledb")
        version = self.sql("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'")
        try:     # QuantumLeap's location columns are PostGIS geometries
            self.sql("CREATE EXTENSION IF NOT EXISTS postgis")
            postgis = "PostGIS " + self.sql("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
        except RestoreError:
            postgis = f"no PostGIS (tables with geometry columns will fail; use e.g. {DEFAULT_IMAGE})"
        print(f"[db]      TimescaleDB {version}, {postgis} in {self.container}/{self.database}")


def ident(name):
    return '"' + name.replace('"', '""') + '"'


def literal(value):
    return "'" + value.replace("'", "''") + "'"


def docker(*args, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RestoreError(f"docker {' '.join(args[:2])}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def ensure_local_container(name, image, port, password):
    """The default target: a TimescaleDB container on the local stack network."""
    state = docker("inspect", "-f", "{{.State.Running}}", name, check=False)
    if state == "true":
        return
    if state == "false":
        docker("start", name)
    else:
        # On the local stack's network when there is one, so its containers (e.g. a local
        # Grafana) reach the database by name; standalone otherwise, for use outside iot-apps
        network = []
        if docker("network", "inspect", NETWORK, check=False) != "":
            network = ["--network", NETWORK]
        docker("run", "-d", "--name", name, *network, "--label", LABEL,
               "-e", f"POSTGRES_PASSWORD={password}", "-p", f"{port}:5432", image)
        print(f"[db]      started {name} ({image}) on localhost:{port}"
              + (f", network {NETWORK}" if network else ""))
    for _ in range(60):
        # Over TCP: the image's first-start init server answers on the socket and then restarts
        if subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                          capture_output=True).returncode == 0:
            return
        subprocess.run(["docker", "exec", name, "sleep", "1"], capture_output=True)
    raise RestoreError(f"{name} did not become ready")


# ----------------------------------------------------------------------------- exports

class CsvExport:
    """A console COPY export: zip with data/<table>.csv, or a directory of <table>.csv.gz."""

    def __init__(self, path):
        self.path = Path(path)
        self.zip = zipfile.ZipFile(self.path) if self.path.is_file() else None
        self.manifest = json.loads(self.read_text("manifest.json"))
        self.schema = self.manifest["schema"]

    def read_text(self, name):
        if self.zip:
            return self.zip.read(name).decode("utf-8")
        return (self.path / name).read_text(encoding="utf-8")

    def open(self, member):
        if self.zip:
            return self.zip.open(member)
        return gzip.open(self.path / member, "rb")

    def __str__(self):
        return self.path.name


def find_exports(paths):
    """(csv_exports, dumps) found in the given files and directories."""
    csv_exports, dumps = [], []

    def consider(path, scanned=False):
        # In a scanned directory only the console's QuantumLeap files ("quantumleap-..."):
        # a downloads folder also holds Scorpio exports
        if scanned and not path.name.lower().startswith("quantumleap"):
            return
        if path.is_dir() and (path / "manifest.json").exists():
            csv_exports.append(CsvExport(path))
        elif path.is_dir():
            for child in sorted(path.iterdir()):
                consider(child, scanned=True)
        elif path.suffix == ".zip" and zipfile.is_zipfile(path) and \
                "manifest.json" in zipfile.ZipFile(path).namelist():
            csv_exports.append(CsvExport(path))
        elif path.suffix == ".dump":
            dumps.append(path)

    for path in paths:
        path = Path(path).expanduser()
        if not path.exists():
            raise RestoreError(f"{path} does not exist")
        consider(path)
    return csv_exports, dumps


# ----------------------------------------------------------------------------- restore

INSERT_BLOCKER = re.compile(r"^CREATE TRIGGER ts_insert_blocker .*?;\s*$", re.M | re.S)


def schema_exists(target, schema):
    return target.sql(f"SELECT 1 FROM pg_namespace WHERE nspname = {literal(schema)}") == "1"


def time_column(target, schema, table, preferred):
    """The hypertable's time dimension: --time-column if present, else the first timestamp."""
    columns = target.sql(
        "SELECT column_name || '|' || data_type FROM information_schema.columns "
        f"WHERE table_schema = {literal(schema)} AND table_name = {literal(table)} "
        "ORDER BY ordinal_position").splitlines()
    types = dict(line.split("|", 1) for line in columns)
    if preferred in types:
        return preferred
    return next((name for name, kind in types.items() if kind.startswith("timestamp")), None)


def make_hypertables(target, schema, tables, args, report, dimensions=None):
    """create_hypertable() for tables that were hypertables at the source; returns how many.

    ``dimensions`` is the export manifest's hypertable_dimensions: the source's time column and
    chunk interval per table. --time-column / --chunk-interval override it; without either, the
    column is detected and the interval is QuantumLeap's default.
    """
    created = 0
    for table in sorted(tables):
        source = (dimensions or {}).get(table) or {}
        column = time_column(target, schema, table,
                             args.time_column or source.get("time_column") or DEFAULT_TIME_COLUMN)
        if not column:
            report.append((schema, table, None, None, "no timestamp column for create_hypertable"))
            continue
        if args.chunk_interval:
            interval = f"INTERVAL {literal(args.chunk_interval)}"
        elif source.get("chunk_interval"):
            interval = f"INTERVAL {literal(source['chunk_interval'])}"
        elif source.get("integer_interval"):     # an integer time column
            interval = str(int(source["integer_interval"]))
        else:
            interval = f"INTERVAL {literal(DEFAULT_CHUNK_INTERVAL)}"
        try:
            # The pre-2.13 signature, which every TimescaleDB 2.x accepts
            target.sql(f"SELECT create_hypertable({literal(ident(schema) + '.' + ident(table))}, "
                       f"{literal(column)}, chunk_time_interval => {interval}, "
                       "if_not_exists => TRUE, migrate_data => TRUE)")
            created += 1
        except RestoreError as error:
            report.append((schema, table, None, None, f"create_hypertable: {error}"))
    return created


def restore_metadata(target, export, report):
    """The export's md_ets_metadata rows into public.md_ets_metadata.

    QuantumLeap reads the NGSI attribute types from these rows and creates a table only when
    its row is missing, so restored tables without them are recreated on its first write.
    The schema's existing rows go first: the schema itself was just recreated.
    """
    entry = export.manifest.get("metadata")
    if not entry:
        return                                   # an older export, or not QuantumLeap
    schema, expected = export.schema, entry.get("rows")
    if entry.get("error") or not entry.get("file"):
        report.append((schema, METADATA_TABLE, expected, None,
                       f"failed at export: {entry.get('error') or 'no file'}"))
        return
    prefix = ident(schema) + "."
    try:
        target.sql(METADATA_DDL)
        target.sql(f"DELETE FROM public.{METADATA_TABLE} "
                   f"WHERE left(table_name, {len(prefix)}) = {literal(prefix)}")
        with export.open(entry["file"]) as stream:
            target.copy_in(f"public.{METADATA_TABLE}", stream)
        restored = int(target.sql(f"SELECT count(*) FROM public.{METADATA_TABLE} "
                                  f"WHERE left(table_name, {len(prefix)}) = {literal(prefix)}"))
        problem = None if expected is None or restored == expected else "row count differs"
    except RestoreError as error:
        restored, problem = None, str(error)
    report.append((schema, METADATA_TABLE, expected, restored, problem))
    print(f"[csv]     {'public.' + METADATA_TABLE:50} {restored if restored is not None else '-':>10} rows"
          f"{'  <-- ' + problem if problem else ''}")


def restore_csv_export(target, export, args, report):
    schema = export.schema
    print(f"\n[csv]     {export} -> schema {schema} "
          f"({len(export.manifest['tables'])} tables, {export.manifest.get('rows_total', '?')} rows)")
    if schema_exists(target, schema):
        if not args.replace:
            raise RestoreError(f"schema {schema} exists in the target; use --replace to recreate it")
        target.sql(f"DROP SCHEMA {ident(schema)} CASCADE")
        print(f"[csv]     dropped existing schema {schema}")

    ddl = export.read_text("schema.sql")
    if re.search(r"\b(public\.)?(geometry|geography)\b", ddl):
        try:
            target.sql("CREATE EXTENSION IF NOT EXISTS postgis")
        except RestoreError as error:
            raise RestoreError(f"the tables use PostGIS, which {target.container} cannot provide "
                               f"(use an image with PostGIS, e.g. {DEFAULT_IMAGE}): {error}") from None
    blockers = len(INSERT_BLOCKER.findall(ddl))
    # The insert blocker would reject every row; create_hypertable() below puts the
    # hypertable back the TimescaleDB way.
    target.script(INSERT_BLOCKER.sub("", ddl))
    if not schema_exists(target, schema):      # a DDL without CREATE SCHEMA
        raise RestoreError(f"schema.sql of {export} did not create schema {schema}")
    print(f"[csv]     schema.sql applied ({blockers} insert blocker trigger(s) left out)")

    hypertables = export.manifest.get("hypertables", [])
    dimensions = export.manifest.get("hypertable_dimensions") or {}
    created = make_hypertables(target, schema, hypertables, args, report, dimensions)
    source = ("as at the source" if dimensions and not (args.time_column or args.chunk_interval)
              else f"time column {args.time_column or DEFAULT_TIME_COLUMN}, "
                   f"chunks of {args.chunk_interval or DEFAULT_CHUNK_INTERVAL}")
    print(f"[csv]     {created} of {len(hypertables)} hypertable(s) created ({source})")

    for entry in export.manifest["tables"]:
        table, expected = entry["table"], entry.get("rows")
        if args.table is not None and not table in args.table:
            print(f"[csv]     {table:50} skipped (not in {args.table})")
            continue
        if args.skip_table is not None and table in args.skip_table:
            print(f"[csv]     {table:50} skipped (in {args.skip_table})")
            continue
        if entry.get("error"):
            report.append((schema, table, expected, None, f"failed at export: {entry['error']}"))
            continue
        table_sql = f"{ident(schema)}.{ident(table)}"
        try:
            with export.open(entry["file"]) as stream:
                target.copy_in(table_sql, stream)
            restored = int(target.sql(f"SELECT count(*) FROM {table_sql}"))
            problem = None if expected is None or restored == expected else "row count differs"
        except RestoreError as error:
            restored, problem = None, str(error)
        report.append((schema, table, expected, restored, problem))
        print(f"[csv]     {table:50} {restored if restored is not None else '-':>10} rows"
              f"{'  <-- ' + problem if problem else ''}")
    restore_metadata(target, export, report)
    target.sql(f"ANALYZE")


# pg_restore -l lines: "<id>; <oid> <oid> <TYPE> <schema or -> <name> <owner>"
TOC_TYPES = sorted([
    "TABLE DATA", "SEQUENCE SET", "SEQUENCE OWNED BY", "FK CONSTRAINT", "DEFAULT ACL", "MATERIALIZED VIEW DATA",
    "MATERIALIZED VIEW", "FOREIGN TABLE", "EVENT TRIGGER", "USER MAPPING", "LARGE OBJECT", "COMMENT", "ACL",
    "SCHEMA", "EXTENSION", "TABLE", "VIEW", "INDEX", "SEQUENCE", "CONSTRAINT", "TRIGGER", "FUNCTION",
    "PROCEDURE", "AGGREGATE", "TYPE", "DOMAIN", "DEFAULT", "RULE", "POLICY", "STATISTICS", "COLLATION",
    "CAST", "OPERATOR", "PUBLICATION", "SERVER", "TEXT SEARCH CONFIGURATION", "TEXT SEARCH DICTIONARY",
], key=len, reverse=True)
TOC_LINE = re.compile(r"^\d+; \d+ \d+ (" + "|".join(map(re.escape, TOC_TYPES)) + r") (\S+) (\S+)")
TIMESCALE_SCHEMAS = frozenset({
    "_timescaledb_internal", "_timescaledb_catalog", "_timescaledb_config", "_timescaledb_cache",
    "_timescaledb_functions", "_timescaledb_debug", "timescaledb_information", "timescaledb_experimental",
    "toolkit_experimental"})
STAMP = re.compile(r"(\d{8}-\d{6})")


class Dump:
    """A pg_dump custom archive, inspected inside the target container."""

    def __init__(self, path, target):
        self.path = Path(path)
        self.target = target
        self.container_path = f"/tmp/{self.path.name}"
        docker("cp", str(self.path), f"{target.container}:{self.container_path}")
        result = subprocess.run(["docker", "exec", target.container, "pg_restore", "-l", self.container_path],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise RestoreError(f"pg_restore -l {self.path.name}: {result.stderr.strip()}")
        self.toc = result.stdout.splitlines()
        self.schemas = set()
        self.hypertables = {}       # schema -> tables that carry TimescaleDB's insert blocker
        for line in self.toc:
            match = TOC_LINE.match(line)
            if match:
                kind, namespace, name = match.groups()
                if kind == "SCHEMA":
                    self.schemas.add(name)
                elif namespace != "-":
                    self.schemas.add(namespace)
                if kind == "TRIGGER" and " ts_insert_blocker " in line:
                    self.hypertables.setdefault(namespace, set()).add(name)
        # Chunks in the archive: a whole-database dump with hypertable rows
        self.has_chunks = any("_timescaledb_internal" in line and "TABLE DATA" in line for line in self.toc)
        self.schemas -= TIMESCALE_SCHEMAS
        stamp = STAMP.search(self.path.name)
        self.sort_key = stamp.group(1) if stamp else ""

    def remove(self):
        subprocess.run(["docker", "exec", self.target.container, "rm", "-f", self.container_path,
                        self.container_path + ".list"], capture_output=True)


def restore_dump(target, dump, schemas, args, report):
    """Restore ``schemas`` of ``dump`` (all of a chunk-carrying whole-database dump)."""
    print(f"\n[dump]    {dump.path.name}: {', '.join(sorted(schemas))}"
          + (" (whole database, with hypertable chunks)" if dump.has_chunks else ""))
    command = ["pg_restore", "-U", target.user, "-d", target.database, "--no-owner", "--no-privileges"]
    if not dump.has_chunks:
        # A filtered table of contents: without the schemas another source provides, the
        # existing public schema, and the ts_insert_blocker triggers -- their function differs
        # between TimescaleDB versions, and create_hypertable() below makes them the proper way
        excluded = dump.schemas - schemas

        def drop(line):
            match = TOC_LINE.match(line)
            if not match:
                return False
            kind, namespace, name = match.groups()
            # TimescaleDB's own schemas too: a structure dump of the whole database carries the
            # chunk tables, which inherit from the hypertables and would block create_hypertable()
            return (namespace in excluded | TIMESCALE_SCHEMAS
                    or (kind == "SCHEMA" and name in excluded | TIMESCALE_SCHEMAS | {"public"})
                    or (kind == "TRIGGER" and " ts_insert_blocker " in line)
                    # Event triggers are the source server's plumbing (prod's auto_grant_trigger
                    # grants every new table to a "readonly" role) and would fail the restore
                    or kind == "EVENT TRIGGER")
        kept = [line for line in dump.toc if not drop(line)]
        subprocess.run(["docker", "exec", "-i", target.container, "sh", "-c", f"cat > {dump.container_path}.list"],
                       input="\n".join(kept) + "\n", text=True, check=True)
        command += ["-L", f"{dump.container_path}.list"]
    if dump.has_chunks:
        target.sql("SELECT timescaledb_pre_restore()")
    result = subprocess.run(["docker", "exec", target.container, *command, dump.container_path],
                            capture_output=True, text=True)
    if dump.has_chunks:
        target.sql("SELECT timescaledb_post_restore()")
    errors = [line for line in result.stderr.splitlines() if "error:" in line.lower()]
    # pg_restore carries on past an error, so name the problem rather than stopping at it
    problem = f"{len(errors)} pg_restore error(s), first: {errors[0]}" if errors else None
    tables = sum(int(target.sql(f"SELECT count(*) FROM pg_tables WHERE schemaname = {literal(s)}") or 0)
                 for s in schemas)
    report.append(("(dump)", dump.path.name, None, None, problem))
    print(f"[dump]    restored {tables} table(s){'  <-- ' + problem if problem else ''}")
    if not dump.has_chunks:
        wanted = {s: t for s, t in dump.hypertables.items() if s in schemas}
        created = sum(make_hypertables(target, s, t, args, report) for s, t in wanted.items())
        print(f"[dump]    {created} of {sum(map(len, wanted.values()))} hypertable(s) created; "
              "a dump without chunks has no hypertable rows: use a CSV export for the data")


def plan_dumps(dumps, csv_schemas, existing, replace):
    """[(dump, schemas)]: each schema from one source -- CSV export, else the newest dump."""
    plan, claimed = [], set(csv_schemas)
    # Whole-database dumps with chunks first, then newest first (timestamp in the file name)
    ordered = (sorted([d for d in dumps if d.has_chunks], key=lambda d: d.sort_key, reverse=True)
               + sorted([d for d in dumps if not d.has_chunks], key=lambda d: d.sort_key, reverse=True))
    existing = existing - {"public"}           # always there; restoring into it is fine
    for dump in ordered:
        wanted = dump.schemas - claimed
        if not replace:
            for schema in sorted(wanted & existing):
                print(f"[dump]    {dump.path.name}: schema {schema} exists in the target; use --replace")
            wanted -= existing
        if dump.has_chunks or wanted:
            plan.append((dump, dump.schemas if dump.has_chunks else wanted))
            claimed |= dump.schemas if dump.has_chunks else wanted
        else:
            print(f"[dump]    {dump.path.name}: every schema it holds comes from another source; skipped")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("exports", nargs="+", help="export files or directories")
    parser.add_argument("--container", default="quantumleap-db", help="target container (default quantumleap-db)")
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="image when creating the default container")
    parser.add_argument("--port", type=int, default=5434, help="host port of a created container")
    parser.add_argument("--database", default="quantumleap")
    parser.add_argument("--table", nargs='*', action='extend', help="Table to include. If no tables are selected, all tables are included.")
    parser.add_argument("--skip-table", nargs='*', action='extend', help="Tables to skip.")
    parser.add_argument("--user", default="postgres")
    parser.add_argument("--password", default="postgres", help="password of a created container")
    parser.add_argument("--replace", action="store_true", help="drop and recreate schemas that exist")
    parser.add_argument("--time-column", help="hypertable time column, overriding the export's "
                        f"(default: as at the source, else {DEFAULT_TIME_COLUMN})")
    parser.add_argument("--chunk-interval", help="chunk interval of recreated hypertables, overriding "
                        f"the export's (default: as at the source, else {DEFAULT_CHUNK_INTERVAL})")
    args = parser.parse_args()

    try:
        csv_exports, dumps = find_exports(args.exports)
        if not csv_exports and not dumps:
            raise RestoreError("no CSV exports (.zip / directory with manifest.json) or .dump files found")
        if args.container == "quantumleap-db":
            ensure_local_container(args.container, args.image, args.port, args.password)
        target = Target(args.container, args.database, args.user)
        target.ensure_database()
        report = []
        # One CSV export per schema: the newest (exported_at in its manifest)
        newest = {}
        for export in csv_exports:
            current = newest.get(export.schema)
            if current is None or export.manifest["exported_at"] > current.manifest["exported_at"]:
                newest[export.schema] = export
        for export in csv_exports:
            if newest[export.schema] is not export:
                print(f"[csv]     {export}: a newer export of {export.schema} is given; skipped")
        csv_exports = list(newest.values())
        csv_schemas = set(newest)
        existing = set(target.sql("SELECT nspname FROM pg_namespace").splitlines())
        loaded = [Dump(path, target) for path in dumps]
        try:
            for dump, schemas in plan_dumps(loaded, csv_schemas, existing, args.replace):
                if args.replace:
                    for schema in sorted(schemas & existing - {"public"}):
                        target.sql(f"DROP SCHEMA {ident(schema)} CASCADE")
                restore_dump(target, dump, schemas, args, report)
        finally:
            for dump in loaded:
                dump.remove()
        for export in csv_exports:           # last: they hold the hypertable rows
            restore_csv_export(target, export, args, report)
    except RestoreError as error:
        sys.exit(f"ERROR: {error}")

    problems = [r for r in report if r[4]]
    rows = sum(r[3] or 0 for r in report)
    print(f"\nRestored {len(report) - len(problems)} of {len(report)} item(s), {rows} rows, into "
          f"{args.container}/{args.database}"
          + (f" (localhost:{args.port})" if args.container == "quantumleap-db" else ""))
    for schema, table, expected, restored, problem in problems:
        print(f"  {schema}.{table}: {problem} (expected {expected}, restored {restored})")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
