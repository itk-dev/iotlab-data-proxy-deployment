# QuantumLeap

* QuantumLeap with [Timescale](https://quantumleap.readthedocs.io/en/latest/admin/timescale/) database.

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
