# shellcheck shell=bash

table="${args["table"]}"
schema="${args["--schema"]}"

if [[ -t 0 ]]; then
	(>&2 echo No input)
	exit 1
fi

echo "Importing data into $schema.$table …"

# https://www.postgresql.org/docs/current/app-psql.html#APP-PSQL-META-COMMANDS-COPY
docker compose --project-name iotlab-data-proxy-deployment-quantumleap \
	exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --echo-all --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME" --command "\copy \"'"$schema"'\".\"'"$table"'\" FROM stdin WITH (FORMAT csv, HEADER)"'

echo "Done."
