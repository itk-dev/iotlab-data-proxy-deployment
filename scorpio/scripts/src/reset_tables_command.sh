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
		exec --no-TTY scorpio-db bash -c 'psql --dbname "$POSTGRES_DB" --username "$POSTGRES_USER" --echo-all --command "TRUNCATE '"$table"' CASCADE"'
done
