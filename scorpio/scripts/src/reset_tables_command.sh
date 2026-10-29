# shellcheck shell=bash

# https://github.com/bashly-framework/bashly/tree/master/examples/repeatable-flag#readme
eval "tables=(${args[--table]:-})"

if [[ "${args[--all]:-}" ]]; then
	tables=(
		contexts
		csource
		csourceinformation
		entity
		entitymap
		flyway_schema_history
		registry_subscriptions
		spatial_ref_sys
		subscriptions
		temporalentity
		temporalentityattrinstance
		tenant
	)
fi

# shellcheck disable=SC2154
for table in "${tables[@]}"; do
	# https://www.postgresql.org/docs/current/sql-truncate.html
	docker compose --project-name iotlab-data-proxy-deployment-scorpio \
		exec --no-TTY scorpio-db bash -c 'PGPASSWORD=$SCORPIO_POSTGRES_PASSWORD psql --dbname "$SCORPIO_POSTGRES_DATABASE" --username "$SCORPIO_POSTGRES_USERNAME" --echo-all --command "TRUNCATE '"$table"' CASCADE"'

	docker compose --project-name iotlab-data-proxy-deployment-scorpio \
		exec --no-TTY scorpio-db printenv
done
