# shellcheck shell=bash

path="${args[path]:-}"
# https://github.com/bashly-framework/bashly/tree/master/examples/repeatable-flag#readme
eval "tables=(${args[--table]:-})"
eval "skip_tables=(${args["--skip-table"]:-})"

# shellcheck disable=SC2154
if [ "${#tables[@]}" -eq 0 ] && [ "${#skip_tables[@]}" -eq 0 ]; then
	(>&2 echo "missing options: --table or --skip-table must be used")
	exit 1
fi

dump_path=$(realpath "${path}")

if [ ! -f "$dump_path" ]; then
	(>&2 echo Cannot read file "$dump_path")
	exit 1
fi

# Build a pattern for use with `grep`
if [ "${#tables[@]}" -eq 0 ]; then
	table_pattern="."
else
	# https://stackoverflow.com/a/2317171
	table_pattern=$(printf "|%s" "${tables[@]}")
	table_pattern="${table_pattern:1}"
fi

if [ "${#skip_tables[@]}" -eq 0 ]; then
	skip_table_pattern="table_that_does_not_exist"
else
	skip_table_pattern=$(printf "|%s" "${skip_tables[@]}")
	skip_table_pattern="${skip_table_pattern:1}"
fi

compose() {
	QUANTUMLEAP_POSTGRES_PASSWORD='x' QUANTUMLEAP_POSTGRES_DATABASE='x' QUANTUMLEAP_POSTGRES_USERNAME='x' \
		docker compose --file docker-compose.server.yml "$@"
}

image_name=$(compose config --images quantumleap-timescale)

# See
# https://stackoverflow.com/questions/37038193/exclude-table-during-pg-restore
# for details on the `<(pg_restore --list …)` incantation.
#
# See
# https://stackoverflow.com/questions/53189581/pg-dump-without-setting-search-path
# for details on the `grep --invert-match 'SELECT pg_catalog.set_config'`
# incantation.
docker run --env "POSTGRES_PASSWORD=required-by-the-image-but-no-used-since-we-are-only-dumping-to-stdout" --volume "$dump_path:$dump_path" --rm "$image_name" bash -c "
     pg_restore --data-only --verbose \
         --use-list <(pg_restore --list '$dump_path' | grep ' TABLE DATA public $table_pattern ' | grep --invert-match ' TABLE DATA public $skip_table_pattern ') \
         '$dump_path' \
         --file -
         " | grep --invert-match 'SELECT pg_catalog.set_config'
