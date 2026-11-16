# shellcheck shell=bash

show_tables_summary="${args["--show-tables-summary"]:-}"

if [[ -t 0 ]]; then
	(>&2 echo No input)
	exit 1
fi

docker compose --project-name iotlab-data-proxy-deployment-quantumleap \
	exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"'

if [[ "$show_tables_summary" ]]; then
	docker compose --project-name iotlab-data-proxy-deployment-quantumleap \
		exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME"' <<'SQL'
-- https://stackoverflow.com/a/2611745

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
fi
