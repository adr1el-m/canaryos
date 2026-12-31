# CanaryOS

A canary deployment with an actual canary. His name is Barnaby. He's made of foam.

A bad release lowers a tiny anvil marked *Tech Debt*. The controller trips, retracts the winch and reports an unhealthy service. When the baseline returns and the top switch confirms the winch is home, Barnaby gets a printed certificate of survival.

Built for the [Admiral Holiday Pi Bake Off](https://admrl.co/holiday-pi-bake-off). **Bench prototype.** The simulator runs without peripherals. The physical stroke, camera, printer and Admiral rollback still need a witnessed run on the assembled rig.

[Build and calibration](docs/bench.md) · [Film and evidence checklist](docs/demo.md) · [Container builds](https://github.com/adr1el-m/canaryos/actions)

## Run a drill

With Docker running, from the repository root:

```sh
docker build -t canaryos .
docker run --rm -p 127.0.0.1:8080:8080 -v barnaby:/data canaryos
```

Open [the station](http://127.0.0.1:8080) and choose **Run a drill**. Watch the travel estimate cross 84%, return to zero, then open the PDF. A drill runs inside one process. It proves the controller and report path, without changing anything on Admiral.

For Python 3.12, install [requirements.txt](requirements.txt) in a virtual environment. Run `CANARY_DATA_DIR=./data python -m canaryos.main` on a trusted network. Run `python -m pytest -q` for the test suite.

## Reproduce the deployment on Admiral

1. Use an Admiral device and a separate SD card for this project. Keep the original card intact. Import [the baseline](docker-compose.yml) as a configuration. Use the same published image in both configurations, pinned to a successful [build's full Git SHA](https://github.com/adr1el-m/canaryos/actions) in place of `latest`. If the registry requires authentication, use a registry the device can pull from. Both configurations default to simulation.
2. Deploy the baseline. Open port 8080 through your device tunnel or trusted LAN. Wait for HTTP 200 and at least three minutes of stable operation. Leave the drill button alone during probation.
3. Create a new configuration from [the fault file](docker-compose.cursed.yml). Keep the same device, service name and volume. Deploy it. In simulation, the fault starts automatically. A physical run requires the local button.
4. Watch the workload status on Admiral. The controller records the first trip on the volume, commands a return and holds HTTP 503. After a grace period it also exits with code 42 if still running. A retry preserves the original incident and cannot start another descent.
5. Check Admiral's recorded rollback reason, time and previous configuration. Check that the baseline returns HTTP 200 and the incident number matches the report. If you restored it manually, say so. A PDF alone cannot establish who restored the service. Use a new configuration version for another attempt.

The fault is a configuration change. Both releases deliberately run the same code. The Uno can stop or retract without the Pi. Admiral restores the service that can verify the return and issue the report. See [Admiral workload rollback](https://docs.admrl.co/core-concepts/configurations/) and [health checks](https://docs.admrl.co/core-concepts/multi-service-workloads/).

## What the station records

| Path | Output |
| --- | --- |
| `/healthz` | Service health, release and reason |
| `/api/status` | Sensor readings, source mode and current incident |
| `/api/hud.jpg` | HDMI display frame |
| `/api/camera.mjpg` | USB video or a labeled schematic |
| `/api/postmortems/latest.json` | Latest recovery in this session |
| `/api/postmortems/latest.pdf` | Last saved A4 certificate on this volume |

The simulated winch is a model. The real winch estimates travel from commanded steps. Switches independently report the endpoints. Neither is a measurement of the distance to the bird. The optional [witness](docker-compose.witness.yml) measures availability from another device. Its outage duration includes polling delay.

The server binds port 8080 and has no login. Keep it on an isolated bench network. Frame only the cage, with an opaque backdrop. Face detection can miss people. For hardware tests use a separate data volume and never publish camera frames without review.

MIT · [License](LICENSE)
