# Recoverwatch

## Run locally with Python 3.11

```bash
export PYTHONPATH=src
python3 -m unittest discover -s tests -v
python3 -m recoverwatch --root state/demo demo
python3 -m recoverwatch bench --size 200 --repeats 5
python3 -m recoverwatch fuzz --rounds 30 --seed 42
python3 -m recoverwatch --root state/demo call permit-view --data '{"run":"trial-a","ticket":"shift-4"}'
```

## Workbench

Recoverwatch enrolls vehicle inference recovery trials, verifies worker intake receipts, previews time-to-recovery curves, and issues external bulletins. Deployment and replay permits reference the bulletin for their registered cohort. The command-line workbench uses the same operation registry as the HTTP service.

```bash
python3 -m recoverwatch --root state/field call enroll --file examples/trial.json
python3 -m recoverwatch --root state/field call scope-set --file examples/scope.json
python3 -m recoverwatch --root state/field call intake --file examples/page.json
```

`serve --audience recipient` exposes published bulletin operations for downstream readers. The workbench on the default `staff` listener also exposes intake, private previews, and permits. See [the request guide](docs/SPEC.md) and [the storage design](docs/DESIGN.md).

## Optional deployment

```bash
docker compose up -d --build
curl http://127.0.0.1:21510/healthz
docker compose down
```
