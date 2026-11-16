# Data proxy deployment

ITK Dev deployment for the [IoTLab Data proxy](https://github.com/ITKTechLab/iotlab-data-proxy).

See [Installation](#installation) for instructions on how the install this project.

See [quantumleap/Migration.md](quantumleap/Migration.md) for details on migrating QuantumLeap data.

> [!NOTE]
> Some challenges we're facing:
>
> * "[timescale/timescaledb-ha:pg18-oss does not include timescale
>   extension](https://github.com/timescale/timescaledb-docker/issues/363)"
> * The `md_ets_metadata` table is missing in the QuantumLeap data export

The setup consists of four docker compose setups:

1. The main (Symfony) app with nginx (<https://iotlab-data-proxy-deployment.local.itkdev.dk/>)
2. A [Scorpio](https://scorpio.readthedocs.io/) broker
3. A [QuantumLeap](https://quantumleap.readthedocs.io/) instance
4. A [Grafana](https://grafana.com/) instance

nginx is used as a frontend to the app and proxies requests to the two data vehichles, Scorpio and QuantumLeap. A shared
docker network, `iotlab-data-proxy-data-vehicle`, is used to connect nginx to the data vehichles.

In addition, a Grafana setup is also included (<https://grafana.iotlab-data-proxy-deployment.local.itkdev.dk/>).

See [Docker compose overview](#docker-compose-overview) for more details on the docker compose setup.

## Data vehicles

| Data vehicle | API base path  | Example request path        |
|--------------|----------------|-----------------------------|
| Scorpio      | `/scorpio`     | `/scorpio/ngsi-ld/v1/types` |
| QuantumLeap  | `/quantumleap` | `/quantumleap/v2/entities`  |

nginx is using the Symfony app to authenticate all requests to a data vehicle using the [ngx_http_auth_request_module
module](https://nginx.org/en/docs/http/ngx_http_auth_request_module.html).

### Health endpoints

Health endpoints in the data vehicles are using basic auth rather that using the Symfony app as an auth server. See
[Installation](#installation) for details.

| Data vehicle | Health endpoint       |
|--------------|-----------------------|
| Scorpio      | `/scorpio/q/health`   |
| QuantumLeap  | `/quantumleap/health` |

## Installation

The first thing to do is to create `.docker/nginx.htpasswd` with username and password for data vehicle health
endpoints, e.g.

``` shell
htpasswd -cb .docker/nginx.htpasswd health an-apple-a-day-…
```

Now we're ready for [a development installation](#development) or [a production installation](#production).

### Development

For development the following files are needed:

``` text
.
├── .env
├── docker-compose.yml
├── grafana
│   ├── .env
│   └── docker-compose.yml
├── quantumleap
│   ├── .env
│   └── docker-compose.yml
└── scorpio
    ├── .env
    └── docker-compose.yml
```

First, create `.env` by copying `.env.example`. The rest of the `.env` files (in subfolders) must be created manually
and filled with example values from the "Scorpio", "QuantumLeap" and "Grafana" sections in `.env`, respectively.
`COMPOSE_PROJECT_NAME` must be defined in the `.env` files and use the names shown in [Docker compose
overview](#docker-compose-overview), e.g.

``` dotenv
# scorpio/.env
COMPOSE_PROJECT_NAME=iotlab-data-proxy-deployment-scorpio

SCORPIO_VERSION=java-latest

# https://hub.docker.com/r/postgis/postgis/tags
SCORPIO_POSTGIS_VERSION=18-master

# The default values (cf. https://github.com/ScorpioBroker/ScorpioBroker/blob/development-quarkus/AllInOneRunner/src/main/resources/application.properties)
SCORPIO_POSTGRES_USERNAME=local_postgres
SCORPIO_POSTGRES_PASSWORD=local_postgres
SCORPIO_POSTGRES_DATABASE=local_postgres
```

and

``` dotenv
# quantumleap/.env
COMPOSE_PROJECT_NAME=iotlab-data-proxy-deployment-quantumleap

…
```

and

``` dotenv
# grafana/.env
COMPOSE_PROJECT_NAME=iotlab-data-proxy-deployment-grafana

…
```

Run

``` shell
task dev:check
```

to check that all required variables have been defined in the `.env` files.

When all configuration is in place, all containers can be started by running

``` shell
task dev:start
```

### Production

For production we use [`itkdev-docker-compose-server`](https://github.com/itk-devops/devops_itkdev-docker-server) and
hence `docker-compose.server.yml` and `.env.docker.local` in all folders containing a docker compose setup, i.e. the
following files are needed:

``` text
.
├── .env.docker.local
├── docker-compose.server.yml
├── grafana
│   ├── .env.docker.local
│   └── docker-compose.server.yml
├── quantumleap
│   ├── .env.docker.local
│   └── docker-compose.server.yml
└── scorpio
    ├── .env.docker.local
    └── docker-compose.server.yml
```

Start by creating `.env.docker.local` containing something like

``` dotenv
COMPOSE_PROJECT_NAME=iotlab-data-proxy-deployment
COMPOSE_SERVER_DOMAIN=iotlab-data-proxy-deployment.server.com
```

and then create the rest of the `.env.docker.local` files. The ones in `scorpio/` and `quantumleap/` must contain select
environment variables from `.env.example`, and all three should define a unique value for `COMPOSE_PROJECT_NAME`.

Run `task prod:check` to check that they are in place and that `itkdev-docker-server` can be run. Notice that
`prod:check` also performs additional checks to ensure that everything is ready for production.

After the initial configuration is defined, run

``` shell
task prod:start
```

to start all containers.

Additional tasks can be used to manage the project on the server:

``` text
prod:check    -- Check that server compose setup is ready
prod:restart  -- Restart prod setup
prod:start    -- Start prod setup
prod:status   -- Show status for all prod containers
prod:stop     -- Stop prod setup
```

For more fine-grained control, run `itkdev-docker-server` directly.

### Post installation

> [!NOTE]
> The examples in this section use `task dev:…`, but for production `task prod:…` must be used.

1. Create an app admin user and sign in:

   ``` shell
   task dev:app:compose -- exec phpfpm php bin/console app:user:create admin@example.localhost --role ROLE_ADMIN
   task dev:app:compose -- exec phpfpm php bin/console app:user:login admin@example.localhost
   ```

2. Reset the Grafana admin password:

   ``` shell
   task dev:grafana:compose -- exec grafana grafana cli admin reset-admin-password --password-from-stdin
   ```

## Tying it all together

We need a subscription that sends all data from Scorpio to QuantumLeap. A task can help with that:

``` shell
task scorpio:quantumleap:subscription:create
```

Check that the subscription has been created:

``` shell
task scorpio:subscriptions:get
```

Create an entity in Scorpio to check that the subscription works:

``` shell name=scorpio-entity-create
docker compose --project-name iotlab-data-proxy-deployment-scorpio exec --no-TTY scorpio \
  curl --silent --verbose --show-error http://localhost:9090/ngsi-ld/v1/entities --header 'content-type: application/json' --data @- <<'JSON'
{
  "id": "urn:test-entity",
  "type": "test",
  "temperature": {
    "value": 23,
    "type": "Property"
  },
  "pressure": {
    "value": 720,
    "type": "Property"
  }
}
JSON
```

Show the subscription:

``` shell
task scorpio:subscriptions:get
```

and check `timesSent` (or `timesFailed`) and other stuff.

Update the entity:

``` shell name=scorpio-entity-update
docker compose --project-name iotlab-data-proxy-deployment-scorpio exec --no-TTY scorpio \
  curl --silent --verbose --show-error http://localhost:9090/ngsi-ld/v1/entities/urn:test-entity/attrs --header 'content-type: application/json' --request PATCH --data @- <<'JSON'
{
  "temperature": {
    "value": 87,
    "type": "Property"
  }
}
JSON
```

Check that the subscription has been sent more times:

``` shell
task scorpio:subscriptions:get
```

and check the entities in QuantumLeap:

``` shell
task quantumleap:entities:get
```

Check the health endpoints using the credentials created in [Installation, step 1](#installation):

``` shell
task data-vehicles:check-health USERNAME=health PASSWORD=an-apple-a-day-…
```

## Updating

After everything has been installed (and tested to work), updating everything can conveniently be done by running

``` shell
task update
```

## Grafana

Run

``` shell
task --dir grafana/plugins update
```

to update all (currently just one, [NGSI-LD Grafana datasource
plugin](https://github.com/bfi-de/ngsild-grafana-datasource)) Grafana plugins.

## Docker compose overview

When everything is running, four docker compose projects are alive:

|             | Project name                             | Compose file                                                       |
|-------------|------------------------------------------|--------------------------------------------------------------------|
| App         | iotlab-data-proxy-deployment             | [`docker-compose.yml`](docker-compose.yml)                         |
| Scorpio     | iotlab-data-proxy-deployment-scorpio     | [`scorpio/docker-compose.yml`](scorpio/docker-compose.yml)         |
| QuantumLeap | iotlab-data-proxy-deployment-quantumleap | [`quantumleap/docker-compose.yml`](quantumleap/docker-compose.yml) |
| Grafana     | iotlab-data-proxy-deployment-grafana     | [`grafana/docker-compose.yml`](grafana/docker-compose.yml)         |

For convenience, we have tasks to run compose commands for all four parts:

``` shell
* task compose:             Run App compose command, e.g. `task compose -- ps`
* task quantumleap:compose: Run QuantumLeap compose command, e.g. `task quantumleap:compose -- ps`
* task scorpio:compose:     Run Scorpio compose command, e.g. `task scorpio:compose -- ps`
* task grafana:compose:     Run Grafana compose command, e.g. `task grafana:compose -- ps`
```

but for everyday work, "start" and "stop" tasks will be enough:

``` shell
* quantumleap:start:                             Start all QuantumLeap containers
* quantumleap:stop:                              Stop all QuantumLeap containers
* scorpio:start:                                 Start all Scorpio containers
* scorpio:stop:                                  Stop all Scorpio containers
* grafana:start:                                 Start all Grafana containers
* grafana:stop:                                  Stop all Grafana containers
```

``` mermaid
architecture-beta
    group app[App]

    service app_db[Database] in app
    service app_symfony[Symfony] in app
    service app_nginx(internet)[nginx] in app

    app_nginx:L -- R:app_symfony
    app_symfony:T -- B:app_db

    group scorpio[Scorpio]

    service scorpio_scorpio[Scorpio] in scorpio
    service scorpio_db[PostGIS] in scorpio

    scorpio_scorpio:B -- T:scorpio_db

    group quantumleap[QuantumLeap]

    service quantumleap_quantumleap[QuantumLeap] in quantumleap
    service quantumleap_redis[Redis] in quantumleap
    service quantumleap_timescale[Timescale] in quantumleap

    quantumleap_quantumleap:L -- R:quantumleap_redis
    quantumleap_quantumleap:L -- R:quantumleap_timescale

    app_nginx:B <--> T:quantumleap_quantumleap
    app_nginx:R <--> L:scorpio_scorpio

    group grafana[Grafana]

    service grafana_grafana[Grafana] in grafana

    app_nginx:T <--> B:grafana_grafana
```

All data for data vehicles and Grafana is stored in the `.docker/data` folder.
