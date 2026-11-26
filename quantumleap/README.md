# QuantumLeap

* QuantumLeap with [Timescale](https://quantumleap.readthedocs.io/en/latest/admin/timescale/) database.

## Restore data from dump

1. Import data from dump into `mtaarhus-kommune` schema:

   ``` shell name=restore-0-python
   # ./dumps/quantumleap-mtaarhus-kommune-data-20260929-135332.zip \

   python3 ./quantumleap-restore/restore_quantumleap_db.py --container=iotlab-data-proxy-deployment-quantumleap-quantumleap-timescale-1 \
     ./dumps/quantumleap-mtaarhus-kommune-data-20261124-140555.zip \
     --database=local_postgres \
     --user=local_postgres \
     --replace \
     --table=etaccelerometer-sensor \
     --table=etweatherobservation
   ```

2. Update table owner to `local_postgres`

   ``` shell name=restore-1-postgres-admin-update-owner
   docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"' <<'EOF'

   \dt+;

   SELECT USER;

   \du+;

   DO
   $$
   DECLARE
      table_record regclass;
   BEGIN
     FOR table_record IN
      -- https://www.postgresql.org/docs/current/functions-matching.html#FUNCTIONS-POSIX-REGEXP
      SELECT FORMAT('"%s"."%s"', table_schema, table_name) FROM information_schema.tables WHERE table_schema = 'mtaarhus-kommune'
     LOOP
       EXECUTE format('ALTER TABLE %s OWNER TO %s', table_record, 'local_postgres');
     END LOOP;
   END;
   $$;

   \dt+;

   EOF
   ```

3. Move tables from `mtaarhus-kommune` schema to `public`:

   ``` shell name=restore-2-postgres-admin-move-tables
   docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"' <<'EOF'

   \dt+;

   -- https://dba.stackexchange.com/a/237854
   DO
   $$
   DECLARE
      table_record regclass;
   BEGIN
     FOR table_record IN
      SELECT FORMAT('"%s"."%s"', table_schema, table_name) FROM information_schema.tables WHERE table_schema = 'mtaarhus-kommune'
     LOOP
       EXECUTE format('ALTER TABLE %s SET SCHEMA public', table_record);
     END LOOP;
   END;
   $$;

   \dt+;

   EOF
   ```

4. Update QuantumLead table metadata:

   ``` shell name=restore-3-postgres-admin-update-metadata
   docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"' <<'EOF'

   UPDATE md_ets_metadata SET table_name = REGEXP_REPLACE(table_name, '^"mtaarhus-kommune"\.', '');
   SELECT * FROM md_ets_metadata;

   EOF
   ```

5. Clean up QuantumLeap metadata:

   ``` shell name=restore-4-postgres-metadata-cleanup
   docker compose exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'EOF'
   DELETE FROM public.md_ets_metadata WHERE table_name IN (
       '"etfall-detection-sensoe"',
       '"etfall-detection-sensor"'
   );

   SELECT * FROM public.md_ets_metadata;
   EOF
   ```

6. Check that QuantumLeap responds:

   ```shell name=restore-5-quantumleap-api-test
   docker compose --project-name iotlab-data-proxy-deployment-quantumleap exec quantumleap curl --silent --show-error http://localhost:8668/v2/entities
   ```

---

<https://quantumleap.readthedocs.io/en/latest/user/using/#data-insertion>

``` shell name=example-notity
docker compose exec --no-TTY quantumleap curl http://localhost:8668/v2/notify --header 'content-type: application/json' --data @- <<'EOF'
{
    "subscriptionId": "5ce3dbb331dfg9h71aad5deeaa",
    "data": [
        {
            "id": "Room1",
            "temperature":
               {
                 "value": "10",
                 "type": "Number"
               },
             "pressure":
               {
                 "value": "12",
                 "type": "Number"
               },
            "type": "Room"
        }
    ]
}
EOF
```

``` shell name=example-entities
docker compose exec quantumleap curl http://localhost:8668/v2/entities
```

Multi-tenancy (<https://quantumleap.readthedocs.io/en/latest/user/using/#multi-tenancy>):

``` shell
docker compose --project-name iotlab-data-proxy-deployment-quantumleap exec quantumleap curl --silent --show-error http://localhost:8668/v2/entities --header 'Fiware-Service: aarhus-kommune'
```

``` shell
docker compose exec --no-TTY quantumleap-timescale psql --command '
CREATE TABLE public.md_ets_metadata (
	table_name text NOT NULL,
	entity_attrs jsonb NULL,
	CONSTRAINT md_ets_metadata_pkey PRIMARY KEY (table_name),
	CONSTRAINT md_ets_metadata_table_name_not_null NOT NULL table_name
);
'
```

Why does Postgres ignore the password?

``` shell name=postgres-inspect
docker compose exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'EOF'
SELECT USER;

\dt;

SELECT * FROM public.md_ets_metadata;

-- SELECT es.* FROM "mtaarhus-kommune"."etaccelerometer-sensor" AS es;
EOF
```

``` shell name=old-postgres-metadata-cleanup
docker compose exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'EOF'
DELETE FROM public.md_ets_metadata WHERE table_name IN (
    '"mtaarhus-kommune"."etfall-detection-sensoe"',
    '"mtaarhus-kommune"."etfall-detection-sensor"'
);

SELECT * FROM public.md_ets_metadata;
EOF
```

``` shell name=postgres-admin-setup
docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"' <<'EOF'
SELECT USER;

\dt;

-- SELECT es.* FROM "mtaarhus-kommune"."etaccelerometer-sensor" AS es;

SELECT * FROM pg_user;

-- https://stackoverflow.com/a/10353730
GRANT ALL PRIVILEGES ON public.md_ets_metadata TO "quantumleap";
GRANT ALL ON ALL TABLES IN SCHEMA "mtaarhus-kommune" TO "quantumleap";
-- ALTER DEFAULT PRIVILEGES IN SCHEMA "mtaarhus-kommune" GRANT ALL PRIVILEGES ON TABLES TO "quantumleap";

-- https://stackoverflow.com/a/74111630
GRANT USAGE, CREATE ON SCHEMA public TO "quantumleap";
GRANT USAGE, CREATE ON SCHEMA "mtaarhus-kommune" TO "quantumleap";

-- GRANT USAGE, CREATE ON SCHEMA public TO "postgres";
-- GRANT USAGE, CREATE ON SCHEMA "mtaarhus-kommune" TO "postgres";

\dn+

-- CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public CASCADE;
-- CREATE EXTENSION IF NOT EXISTS timescaledb WITH SCHEMA public CASCADE;

SELECT * FROM "md_ets_metadata";

EOF
```

``` shell
docker compose exec --no-TTY quantumleap-timescale psql --command "\copy public.md_ets_metadata FROM stdin WITH (FORMAT csv, HEADER)" < dumps/quantumleap-mtaarhus-kommune-md_ets_metadata-20261120-101558.csv
```

``` shell name=hmm
# docker compose exec quantumleap-timescale psql --command "SELECT * FROM public.md_ets_metadata"
# docker compose exec quantumleap-timescale psql --dbname local_postgres --user local_postgres --command "SELECT * FROM public.md_ets_metadata"
# docker compose exec quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --command "SELECT * FROM public.md_ets_metadata"'

# https://stackoverflow.com/a/28849656
docker compose exec quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --command "GRANT ALL PRIVILEGES ON public.md_ets_metadata TO $QUANTUMLEAP_POSTGRES_USERNAME"'
echo 'GRANT ALL ON ALL TABLES IN SCHEMA "mtaarhus-kommune" TO local_postgres' | docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"'

docker compose exec quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME" --command "SELECT * FROM public.md_ets_metadata"'


docker compose exec quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME" --command "select distinct table_name from md_ets_metadata"'


docker compose exec quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME" \
    --command "SELECT * FROM '"mtaarhus-kommune'"."etdesk-sensor""'
```


`quantumleap-timescale-1  | 2026-11-24 14:36:49.974 UTC [47] LOG:  execute <unnamed>: select distinct table_name from md_ets_metadata where table_name !~* '"mt.*"[.].*'`

<https://github.com/orchestracities/ngsi-timeseries-api/blob/master/src/translators/sql_translator.py#L736>


``` shell name=temp-python-restore
python3 ./quantumleap-restore/restore_quantumleap_db.py --container=iotlab-data-proxy-deployment-quantumleap-quantumleap-timescale-1 ./dumps/quantumleap-mtaarhus-kommune-data-20260929-135332.zip --replace
```

``` shell name=postgres-move-tables
docker compose exec --no-TTY quantumleap-timescale bash -c 'psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE"' <<'EOF'
SELECT USER;

-- https://dba.stackexchange.com/a/237854

DO
$$
DECLARE
   table_record regclass;
BEGIN
  -- SET LOCAL search_path = xyz;
  FOR table_record IN
   SELECT FORMAT('"%s"."%s"', table_schema, table_name) FROM information_schema.tables WHERE table_schema = 'mtaarhus-kommune'
  LOOP
    EXECUTE format('ALTER TABLE %s SET SCHEMA public',table_record);
  END LOOP;
END;
$$;

DO
$$
DECLARE
   table_record regclass;
BEGIN
  FOR table_record IN
   -- https://www.postgresql.org/docs/current/functions-matching.html#FUNCTIONS-POSIX-REGEXP
   SELECT FORMAT('"%s"."%s"', table_schema, table_name) FROM information_schema.tables WHERE table_schema = 'public' AND table_name !~* '^mt'
  LOOP
    EXECUTE format('ALTER TABLE %s OWNER TO %s', table_record, 'quantumleap');
  END LOOP;
END;
$$;

-- ALTER TABLE %s SET SCHEMA public

-- SELECT FORMAT('ALTER TABLE %s SET SCHEMA public','table_record');
-- ALTER TABLE "mtaarhus-kommune"."ettemperature-sensor" SET SCHEMA public;

\dt;

-- SELECT table_name, REGEXP_REPLACE(table_name, '^"mtaarhus-kommune"\.', '') FROM md_ets_metadata;
UPDATE md_ets_metadata SET table_name = REGEXP_REPLACE(table_name, '^"mtaarhus-kommune"\.', '');

EOF
```


https://quantumleap.readthedocs.io/en/latest/user/using/#data-insertion

``` shell name=quantumleap-entity-insert
docker compose --project-name iotlab-data-proxy-deployment-quantumleap exec --no-TTY quantumleap curl --silent --show-error http://localhost:8668/v2/notify --header 'content-type: application/json' --data @- <<'JSON'
{
 "data": [
  {
   "id": "Room1",
   "temperature": {
    "value": "10",
    "type": "Number"
   },
   "pressure": {
    "value": "12",
    "type": "Number"
   },
   "type": "Hest"
  }
 ]
}
JSON
```
