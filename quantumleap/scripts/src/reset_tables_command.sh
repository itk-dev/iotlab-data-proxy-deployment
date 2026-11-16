# shellcheck shell=bash

# https://github.com/bashly-framework/bashly/tree/master/examples/repeatable-flag#readme
eval "tables=(${args[--table]:-})"
schema="${args["--schema"]}"

# shellcheck disable=SC2154
for table in "${tables[@]}"; do
	# https://www.postgresql.org/docs/current/sql-truncate.html
  echo "Truncating $schema.$table …"

	docker compose --project-name iotlab-data-proxy-deployment-quantumleap \
		exec --no-TTY quantumleap-timescale bash -c 'PGPASSWORD=$QUANTUMLEAP_POSTGRES_PASSWORD psql --dbname "$QUANTUMLEAP_POSTGRES_DATABASE" --username "$QUANTUMLEAP_POSTGRES_USERNAME" --command "TRUNCATE \"'"$schema"'\".\"'"$table"'\""'

	echo "Done."
done
