# Smart Office — AWS Serverless IoT Management Platform

![CI](https://img.shields.io/github/actions/workflow/status/Son2110/AWS-Project/ci.yml?branch=main&label=CI)
![Frontend](https://img.shields.io/badge/React-19%20%7C%20Vite%206%20%7C%20Tailwind%204-61DAFB?logo=react&logoColor=white)
![Backend](https://img.shields.io/badge/AWS%20Lambda-Python%203.12-3776AB?logo=python&logoColor=white)
![IaC](https://img.shields.io/badge/Terraform-%3E%3D1.6-844FBA?logo=terraform&logoColor=white)
![IoT](https://img.shields.io/badge/AWS%20IoT%20Core-MQTT%20%7C%20mTLS%20X.509-FF9900?logo=amazonwebservices&logoColor=white)

A multi-tenant **Full-Stack + Cloud** smart office management platform built on **AWS Serverless**, **AWS IoT Core**, **React 19**, and **Terraform**. Administrators manage organizations, offices, and managers; office managers provision IoT Things with X.509 certificates, monitor real-time telemetry and Device Shadows, push remote configuration updates, automate ON/OFF schedules (UTC+7 → UTC), and receive anomaly email alerts.

---

## Architecture

```mermaid
flowchart TD
    USER["Admin / Manager Browser"] -->|"HTTPS"| CF["Amazon CloudFront"] --> S3["Amazon S3 (SPA)"]
    USER -->|"JWT id_token"| APIGW["API Gateway (REST + Cognito Authorizer)"]
    APIGW --> LAM["24 AWS Lambda Functions (Python 3.12)"]
    LAM --> DDB_OM["DynamoDB: Office & Manager"]
    LAM --> DDB_RC["DynamoDB: RoomConfig (Stream + GSI)"]
    LAM --> DDB_RL["DynamoDB: RoomLog (TTL 30d)"]
    DEV["IoT Hub / Python Simulator (mTLS X.509)"] -->|"MQTT telemetry"| IOT["AWS IoT Core"]
    IOT -->|"Topic Rule SQL"| TELE["HandleTelemetry"]
    TELE --> DDB_RL
    TELE --> DDB_RC
    TELE -.->|"sensor.anomaly (cooldown)"| EB["Amazon EventBridge"] --> SNS["Amazon SNS (Email)"]
    DDB_RC -->|"Stream NEW_AND_OLD_IMAGES"| STR["StreamRoomConfig / AutomationSetup"]
    STR -->|"MQTT config QoS 1"| IOT
    STR -->|"UTC cron"| EB
    EB -->|"Scheduled SET_STATE"| AH["AutomationHandler"] --> IOT
    IOT -.->|"On Failure"| DLQ["Amazon SQS DLQ"]
```

### Unified MQTT Topics
- **Telemetry (Device → Cloud):** `smart-office/{officeId}/{roomId}/telemetry`
- **Config / Command (Cloud → Device):** `smart-office/{officeId}/{roomId}/config`
- **Device Shadow:** `$aws/things/{thingName}/shadow/update`

---

## Key Features
- **Multi-tenant RBAC & Security:** Amazon Cognito User Pool (strong password policy + `Admin`/`Manager` groups), backend JWT claim verification and `orgAlias` isolation, CORS allowlist via env, structured JSON logging with secret redaction, IAM Least Privilege, and SQS DLQ.
- **IoT Device Provisioning:** One-time X.509 certificate generation returned to the browser for ZIP packaging (`jszip` + `file-saver`) — `privateKey` is never logged or persisted in DynamoDB. Deleting a room cleans up EventBridge schedules, detaches policies/principals, deactivates/deletes the certificate, and deletes the Thing.
- **Event-Driven Control & Loop Prevention:** `StreamRoomConfig` forwards only control-field changes to MQTT QoS 1, ignoring telemetry-only writes to avoid infinite DynamoDB Stream feedback loops.
- **Scheduled Automation & Anomaly Alerts:** `AutomationSetup` converts `HH:MM` (`Asia/Ho_Chi_Minh`, `UTC+7`) into EventBridge UTC cron rules (`Room_{roomId}_Auto_ON/OFF`); `HandleTelemetry` emits `sensor.anomaly` events with a 15-minute cooldown to SNS.
- **Performance & Cost Control:** GSI `officeId-roomId-index` eliminates DynamoDB `Scan`; `RoomLog` uses 30-day TTL; `GetData` caps query limits at `500`; Terraform includes an AWS Budgets **\$5/month** alarm.
- **Zero-AWS-Account Testing:** Full unit test suite with `pytest` + `moto` (`mock_aws`), plus optional Docker Compose setup with `Eclipse Mosquitto` and AWS's official open-source `aws/aws-emulator`.

---

## Repository Structure

```text
├── docs/                     # PRD, SRS, and Architecture & Gap Analysis
├── infra/terraform/          # Complete AWS IaC (DynamoDB, Cognito, Lambda, API GW, IoT, EventBridge/SNS, S3/CF, Budgets)
├── lambda/
│   ├── common/               # Shared auth/RBAC, CORS allowlist, DecimalEncoder, logger, validation
│   ├── auth/                 # 8 Cognito authentication handlers
│   ├── crud/                 # 4 Office/Manager/Profile handlers
│   ├── iot/                  # 5 IoT provisioning, config, telemetry & stream handlers
│   ├── read-only/            # 5 query handlers (with GSI & Shadow integration)
│   └── automation/           # AutomationSetup & AutomationHandler (EventBridge)
├── simulator/                # IoT Edge Hub simulator (mTLS X.509 + local Mosquitto modes)
├── local/                    # Docker Compose for Mosquitto & optional aws/aws-emulator
├── src/                      # React 19 + Vite 6 + Tailwind v4 + Recharts management console
├── tests/                    # pytest + moto unit tests
└── .github/workflows/        # CI (gitleaks, pytest, eslint, build, terraform validate) + opt-in OIDC deploy
```

---

## Quick Start (No AWS Account Required)

### 1. Backend Unit Tests (`pytest` + `moto`)
```bash
python -m venv .venv
# Windows
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\pytest -v
```

### 2. Frontend Console
```bash
cp .env.example .env
npm install --legacy-peer-deps
npm run lint
npm run build
npm run dev
```

### 3. Local MQTT Simulator (`Eclipse Mosquitto`)
```bash
docker compose -f local/docker-compose.yml up -d mosquitto
python simulator/iot_device_simulator.py --broker-url mqtt://127.0.0.1:1883 --office-id off-01 --room-id room-101 --count 5 --interval 1
```
See [`local/README.md`](local/README.md) for optional `aws/aws-emulator` integration.

---

## Estimated Dev Cost (AWS Free Tier)
| Service | Monthly Estimate (Dev) |
| :--- | :---: |
| DynamoDB (`PAY_PER_REQUEST`, TTL 30d) | ~\$0.00 (Free Tier) |
| AWS Lambda & API Gateway | ~\$0.00 (Free Tier) |
| Amazon Cognito & SNS | ~\$0.00 (Free Tier) |
| AWS IoT Core (light simulator traffic) | ~\$0.50 |
| S3 + CloudFront + CloudWatch Logs | ~\$1.31 |
| **Total (Dev)** | **~\$1.81 / month** *(guarded by AWS Budgets \$5 alarm)* |

---

## Documentation & Attribution
- Specifications: [`docs/PRD.md`](docs/PRD.md) · [`docs/SRS.md`](docs/SRS.md) · [`docs/ARCHITECTURE_AND_GAP_ANALYSIS.md`](docs/ARCHITECTURE_AND_GAP_ANALYSIS.md)
- Originally built as part of the **AWS First Cloud Journey (FCJ) Workshop** ([`Son2110/fcj-workshop`](https://son2110.github.io/fcj-workshop/)).
- Baseline Lambda/Frontend structure adapted from team reference [`tranngockhiet22062005/smart-office`](https://gitlab.com/tranngockhiet22062005/smart-office) (`708aef83bc3f138627a218ca866b53367a58d967`), hardened with RBAC, tenant isolation, loop prevention, automation, Terraform IaC, automated tests, and CI/CD.
- Local emulation references [`aws/aws-emulator`](https://github.com/aws/aws-emulator) (CC0-1.0) and `Eclipse Mosquitto` (EPL-2.0).
