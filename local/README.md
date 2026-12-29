# Local Zero-AWS-Account Testing & Demo

This stack lets you test Smart Office end-to-end **without an AWS account**:

1. **Layer 1 — Unit tests (recommended & runs in CI):** `pytest` + `moto` (`mock_aws`, Apache 2.0) in memory.
   ```bash
   python -m venv .venv
   .venv/Scripts/pip install -r requirements-dev.txt   # Windows
   .venv/Scripts/pytest -v
   ```
2. **Layer 2 — Local MQTT broker + Simulator:** `Eclipse Mosquitto` (EPL-2.0).
   ```bash
   docker compose -f local/docker-compose.yml up -d mosquitto
   python simulator/iot_device_simulator.py --broker-url mqtt://127.0.0.1:1883 --office-id off-01 --room-id room-101 --count 5 --interval 1
   ```
3. **Optional — Official `aws/aws-emulator` (CC0-1.0):**
   Build from `https://github.com/aws/aws-emulator` as `smart-office/aws-emulator:local`, then run:
   ```bash
   docker compose -f local/docker-compose.yml --profile aws-emulator up -d
   ```
   Point SDK calls to it via `AWS_ENDPOINT_URL=https://127.0.0.1:9297`.

> **Note:** Local emulators do not fully replace final verification on real AWS for complex IAM policies, Cognito OAuth/OIDC hosted UI, CloudFront caching, or IoT Core mTLS X.509/Device Shadow.
