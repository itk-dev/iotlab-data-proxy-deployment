# Data proxy deployment

ITK Dev deployment for the [IoTLab Data proxy](https://github.com/ITKTechLab/iotlab-data-proxy).

The setup consists of three docker compose setups:

1. The main (Symfony) app with nginx (<https://iotlab-data-proxy-deployment.local.itkdev.dk/>)
2. A Scorpio broker
3. A QuantumLeap instance

nginx is used as a frontend to the app and proxies requests to the two data vehichles, Scorpio and QuantumLeap. A shared
docker network, `iotlab-data-proxy-data-vehicle`, is used to connect nginx to the actual data vehichles.

In addition, a Grafana setup is also included (<https://grafana.iotlab-data-proxy-deployment.local.itkdev.dk/>).

``` mermaid
architecture-beta
    group app(cloud)[App]

    service app_db(database)[Database] in app
    service app_symfony[Symfony] in app
    service app_nginx(internet)[nginx] in app

    app_nginx:L -- R:app_symfony
    app_symfony:T -- B:app_db

    group scorpio(cloud)[Scorpio]

    service scorpio_scorpio[Scorpio] in scorpio
    service scorpio_db(database)[PostGIS] in scorpio

    scorpio_scorpio:B -- T:scorpio_db

    group quantumleap(cloud)[QuantumLeap]

    service quantumleap_quantumleap[QuantumLeap] in quantumleap
    service quantumleap_redis[Redis] in quantumleap
    service quantumleap_timescale(database)[Timescale] in quantumleap

    quantumleap_quantumleap:L -- R:quantumleap_redis
    quantumleap_quantumleap:L -- R:quantumleap_timescale

    app_nginx:B <--> T:quantumleap_quantumleap
    app_nginx:R <--> L:scorpio_scorpio
```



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

This section shows all steps needed to install and update the setup, but a Taskfile is provided to make it easier to
perform the steps. Run `task` to see the list of tasks.

1. Create `.docker/nginx.htpasswd` with username and password for health endpoints, e.g.

   ``` shell
   htpasswd -cb .docker/nginx.htpasswd health an-apple-a-day-…
   ```

2. Create docker network for data vehichles:

   ``` shell name=docker-create-network
   docker network create iotlab-data-proxy-data-vehicle || true
   ```

3. Start data vehicles:

   ``` shell name=data-vehicle-start
   docker compose --file data-vehicles/scorpio/compose.yaml up --detach
   docker compose --file data-vehicles/quantumleap/compose.yaml up --detach
   ```

4. Start the app:

   ``` shell name=start
   docker compose pull --ignore-pull-failures
   docker compose up --detach --remove-orphans --wait
   docker compose exec phpfpm php bin/console doctrine:migrations:migrate --no-interaction
   ```

5. Check the health endpoint using the credentials created in step 1:

   ``` shell name=data-vehicle-check-health
   docker compose exec phpfpm curl --user "health:an-apple-a-day-…" "http://nginx:8080/scorpio/q/health"
   docker compose exec phpfpm curl --user "health:an-apple-a-day-…" "http://nginx:8080/quantumleap/health"
   ```

6. Create an admin user and sign in:

   ``` shell
   docker compose exec phpfpm php bin/console app:user:create admin@example.localhost --role ROLE_ADMIN
   docker compose exec phpfpm php bin/console app:user:login admin@example.localhost
   ```

7. Reset Grafana database

   ``` shell
   task grafana:reset-database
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

``` shell name=scorpio-create-entity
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

``` shell name=scorpio-create-update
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

## Development

The development setup is (currently) the default [ITK-dev docker
setup](https://github.com/itk-dev/devops_itkdev-docker/) with using the [symfony-8
template](https://github.com/itk-dev/devops_itkdev-docker/tree/develop/templates/symfony-8) with any tweaks to host the
Data proxy made in `docker-compose.override.yml` (and `docker-compose.server.override.yml` for production).
