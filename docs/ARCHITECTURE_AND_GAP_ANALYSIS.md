# Kiến trúc hệ thống & Phân tích khoảng trống (Architecture & Gap Analysis)

> **Dự án:** `Son2110/AWS-Project` (Smart Office Management System)  
> **Ngày lập:** 2026-12-29  
> **Phụ thuộc:** [PRD.md](PRD.md) · [SRS.md](SRS.md)

---

## 1. Sơ đồ kiến trúc tổng thể (Target AWS Serverless Architecture)

Sơ đồ mô tả đầy đủ **3 luồng dữ liệu chính**:
1. **Web Management Flow:** Người dùng → CloudFront/S3 → API Gateway (Cognito Authorizer) → Lambda → DynamoDB / IoT Core.
2. **Telemetry & Alert Flow:** Edge Hub / Simulator (mTLS X.509) → IoT Core Topic Rule → `HandleTelemetry` → `RoomLog` (TTL 30d) / `RoomConfig` & EventBridge → SNS Email Alert.
3. **Remote Control & Scheduled Automation Flow:** `RoomConfig` DynamoDB Streams → `StreamRoomConfig` / `AutomationSetup` → EventBridge Cron (`UTC+7 → UTC`) → `AutomationHandler` → IoT Core MQTT → Device + Shadow.

```mermaid
flowchart TD
    subgraph Client["Web & Edge Clients"]
        USER["Admin / Manager Browser"]
        DEV["IoT Hub / Python Simulator (mTLS X.509)"]
    end

    subgraph Edge["Delivery & Identity"]
        CF["Amazon CloudFront"]
        S3["Amazon S3 (Static SPA)"]
        COG["Amazon Cognito (User Pool & Groups)"]
        APIGW["Amazon API Gateway (REST + Authorizer)"]
    end

    subgraph Compute["AWS Lambda (Python)"]
        LAUTH["Auth Lambdas (8)"]
        LCRUD["CRUD & Read-Only Lambdas (9)"]
        LIOT["IoT Lifecycle & Config Lambdas (3)"]
        LTELE["HandleTelemetry"]
        LSTR["StreamRoomConfig"]
        LASET["AutomationSetup"]
        LAHAN["AutomationHandler"]
    end

    subgraph Data["Storage & Messaging"]
        IOT["AWS IoT Core (MQTT + Device Shadow + Policy)"]
        DDB_OM["DynamoDB: Office & Manager"]
        DDB_RC["DynamoDB: RoomConfig (Stream NEW_IMAGE + GSI)"]
        DDB_RL["DynamoDB: RoomLog (TTL 30 days)"]
        EB["Amazon EventBridge (Cron + Custom Bus)"]
        SNS["Amazon SNS (Email Alerts)"]
        DLQ["Amazon SQS (DLQ)"]
        CW["CloudWatch (Logs, Alarms) + AWS Budgets ($5)"]
    end

    USER -->|"HTTPS"| CF --> S3
    USER -->|"JWT id_token"| APIGW
    APIGW -->|"Verify JWT"| COG
    APIGW --> LAUTH --> COG
    LAUTH --> DDB_OM
    APIGW --> LCRUD --> DDB_OM
    LCRUD --> DDB_RC
    LCRUD --> DDB_RL
    LCRUD -->|"get_thing_shadow"| IOT
    APIGW --> LIOT --> DDB_RC
    LIOT -->|"Thing / Cert / Policy"| IOT

    DEV -->|"MQTT telemetry"| IOT
    IOT -->|"Topic Rule SQL"| LTELE
    LTELE --> DDB_RL
    LTELE -->|"Update latest"| DDB_RC
    LTELE -.->|"sensor.anomaly"| EB
    EB --> SNS

    DDB_RC -->|"Stream NEW_IMAGE"| LSTR
    DDB_RC -->|"Stream NEW_IMAGE"| LASET
    LSTR -->|"MQTT config QoS 1"| IOT
    LASET -->|"put_rule UTC cron"| EB
    EB -->|"Scheduled_Event"| LAHAN
    LAHAN -->|"MQTT SET_STATE QoS 1"| IOT
    IOT -->|"MQTT config / Shadow"| DEV

    LTELE -.->|"On Failure"| DLQ
    LSTR -.->|"On Failure"| DLQ
    LAHAN -.->|"On Failure"| DLQ
    Compute -.-> CW
    APIGW -.-> CW
```

---

## 2. Phân tích khoảng trống (Gap Analysis Matrix)

Bảng đối chiếu khách quan dựa trên mã nguồn đã kiểm chứng tại 3 mốc:
- **Hiện trạng `Son2110/AWS-Project` (`origin/main` @ `26707e6`)**
- **Bản tham chiếu GitLab `tranngockhiet22062005/smart-office` (`main` @ `708aef83bc3f138627a218ca866b53367a58d967`)**
- **Đích đến CV-Ready Cloud Architecture**

| Hạng mục | `Son2110/AWS-Project` (`origin/main`) | GitLab `smart-office` (`main`) | Target CV-Ready Architecture |
| :--- | :--- | :--- | :--- |
| **Cấu trúc Lambda** | 20 file `.py` phẳng trong `lambda/` (có typo tên `SmartOfficeCreateOfficecAndManager.py`, thừa `SmartOfficeUserListHandler.py`) | **22 file `.py`** chia 4 thư mục sạch: `auth/` (8), `crud/` (4), `iot/` (5), `read-only/` (5) | **24 file `.py`** chia 5 thư mục (`auth/`, `crud/`, `iot/`, `read-only/`, `automation/`) + `common/` helper dùng chung |
| **IoT Telemetry & Stream Lambdas** | Thiếu `HandleTelemetry.py`, `StreamRoomConfig.py`, `DeleteRoomConfig.py` | **Đầy đủ** 3 hàm (`lambda/iot/`) | Đầy đủ + chống vòng lặp stream + anomaly cooldown |
| **EventBridge Automation** | Chưa có code | Chưa có code (chỉ có trong FCJ Workshop docs) | Có `AutomationSetup.py` & `AutomationHandler.py` + dọn rule khi `OFF`/xóa phòng |
| **SNS Anomaly Alerting** | Chưa có | Chưa có producer trong `HandleTelemetry.py` | Đầy đủ producer `com.smartoffice.iot`/`sensor.anomaly`, EventBridge Rule, SNS Topic & cooldown |
| **Frontend Dependencies** | Thiếu `jszip` & `file-saver` trong `package.json` | **Có đủ** `jszip@^3.10.1` & `file-saver@^2.0.5` để tải bộ cert ZIP | Đầy đủ + states loading/empty/error/retry + hiển thị đơn vị/timezone `UTC+7` |
| **Secret & Env Hygiene** | Không commit `.env` (tốt), chưa có `.env.example` | **Rủi ro:** có file `.env` được commit trong repository | Xóa/không bao giờ commit `.env`, cung cấp `.env.example`, chạy `gitleaks` trong CI |
| **API Gateway Parity** | Template CFN ở FCJ Workshop thiếu `/manager/delete-room-config` (dù FE có gọi) | FE có gọi `/manager/delete-room-config`, không có template API GW trong repo | IaC khai báo đầy đủ **19 paths / 20 methods**, throttling & Gateway Responses |
| **MQTT Topic Consistency** | Lệch giữa CFN (`smart-office/.../command`) và workshop/simulator (`office/.../room/.../config`) | `StreamRoomConfig` & simulator chưa khớp CFN `smart_office_iot_core.yaml` | **Thống nhất 1 chuẩn duy nhất:** `smart-office/{officeId}/{roomId}/telemetry` & `.../config` |
| **Security & RBAC** | Wildcard CORS `*`; thiếu kiểm tra JWT claims/RBAC & tenant isolation ở backend | Wildcard CORS `*`; thiếu backend RBAC/tenant isolation; password min length 6 yếu | CORS allowlist, Cognito Groups + `orgAlias` từ JWT, password >= 8 mạnh, IAM Least Privilege |
| **DynamoDB Indexing** | Thiếu GSI trên `RoomConfigTable` (`officeId` là SK → nguy cơ Scan) | Thiếu GSI trên `RoomConfigTable` | Thêm **GSI `officeId-roomId-index`**, giữ TTL 30d cho `RoomLog` |
| **Reliability (DLQ)** | Chưa có SQS DLQ cho trigger bất đồng bộ | Chưa có SQS DLQ | Gắn **SQS DLQ** + retry policy cho IoT Rule, DynamoDB Streams, EventBridge |
| **IaC trong repo** | Không có (nằm rời bên `fcj-workshop`) | Không có trong repo | **Terraform** (khuyên dùng) hoặc CloudFormation/SAM hợp nhất + AWS Budgets $5 |
| **IoT Simulator** | Không có trong repo | Không có trong repo | `simulator/iot_device_simulator.py` cấu hình qua env/CLI args |
| **CI/CD Pipeline** | `.gitlab-ci.yml` gãy (include `/lambda/.gitlab-ci.yml` không tồn tại) | Đủ 2 file nhưng có typo `$CLOUDFONT_DISTRIBUTION_ID` ở bước `echo` của `src/.gitlab-ci.yml` | **GitHub Actions CI/CD** dùng **AWS OIDC** + `gitleaks` + `pytest` + `eslint` + `vite build` + IaC validate |
| **Automated Tests** | Không có | Không có | **2 lớp:** `pytest` + `moto` (CI nhanh) + integration SDK local với `aws/aws-emulator` & smoke test FE |
| **Local Dev không cần AWS Account** | Không có (phải kết nối AWS thật) | Không có (phải kết nối AWS thật) | **Docker local profile:** `aws/aws-emulator` (CC0 1.0, HTTPS `127.0.0.1:9297`) + `Eclipse Mosquitto` MQTT broker; override `AWS_ENDPOINT_URL` / `MQTT_BROKER_URL` |
| **README & CV Polish** | Vẫn là template mặc định `# React + Vite` | Có README mô tả cơ bản | README chuẩn recruiter (sơ đồ, bảng chi phí, demo, liên kết FCJ Workshop, hướng dẫn deploy/destroy) |

---

## 3. Lộ trình triển khai đề xuất (Phase 0 → Phase 5)

| Phase | Mục tiêu | Đầu ra chính | Tiêu chí hoàn tất (Exit Criteria) |
| :--- | :--- | :--- | :--- |
| **Phase 0 — Baseline Parity & Hygiene** | Đồng bộ cấu trúc code chuẩn từ GitLab + vá lỗi cơ bản | Phân nhóm `lambda/auth`, `crud`, `iot`, `read-only`; bổ sung `HandleTelemetry`, `StreamRoomConfig`, `DeleteRoomConfig`; thêm `jszip`/`file-saver`; thêm `.env.example` & `simulator/iot_device_simulator.py`; sửa các typo tên file/CI. | Cấu trúc repo sạch, không chứa `.env`/secret, `npm run build` pass. |
| **Phase 1 — Automation & Alerting** | Hoàn thiện vòng lặp sự kiện đầy đủ như bản đề xuất FCJ | Thêm `lambda/automation/AutomationSetup.py`, `AutomationHandler.py`; thêm kiểm tra ngưỡng & phát `sensor.anomaly` có cooldown trong `HandleTelemetry.py`; **thống nhất chuẩn MQTT topic `smart-office/{officeId}/{roomId}/...`**. | Chống vòng lặp stream hoạt động; unit logic quy đổi `UTC+7 → UTC` chính xác. |
| **Phase 2 — Security & Data Hardening** | Đạt chuẩn bảo mật & thiết kế dữ liệu Cloud | Module `lambda/common/` (CORS allowlist, `DecimalEncoder`, JWT claims/RBAC & `orgAlias` isolation, structured JSON logger); validate input chặt; Cognito strong password; GSI `officeId-roomId-index`; SQS DLQ. | Manager không gọi được `/admin/*`; không truy cập chéo tenant; không còn `Resource: "*"` không cần thiết. |
| **Phase 3 — Infrastructure as Code (IaC)** | Tái lập 100% hạ tầng AWS bằng code | Thư mục `infra/terraform/` (hoặc AWS SAM/CloudFormation hợp nhất) định nghĩa đầy đủ 100% tài nguyên + AWS Budgets $5 + CloudWatch Alarms + outputs rõ ràng. | `terraform fmt -check && terraform validate` (hoặc `cfn-lint`) pass trong CI. |
| **Phase 4 — Testing, Local Emulator & CI/CD** | Đảm bảo chất lượng tự động chuẩn doanh nghiệp & test offline không cần AWS account | Bộ test `tests/` bằng `pytest` + `moto`; profile Docker local (`Dockerfile` tối giản cho `aws/aws-emulator` + `Eclipse Mosquitto` + script integration test SDK qua `AWS_ENDPOINT_URL`); `.github/workflows/ci.yml` (`gitleaks`, `pytest`, `eslint`, `vite build`, IaC validate) và workflow deploy OIDC opt-in; gỡ hoặc lưu trữ `.gitlab-ci.yml` cũ nếu chuyển hẳn sang GitHub. | Tất cả checks xanh trên PR GitHub; 0 secret bị phát hiện; test local không cần credentials AWS thật. |
| **Phase 5 — CV Showcase & Documentation** | Tối ưu ấn tượng cho nhà tuyển dụng Full-Stack + Cloud | Viết lại `README.md` (badges, sơ đồ kiến trúc, bảng công nghệ & chi phí Free Tier, screenshots/demo, liên kết `Son2110/fcj-workshop` & ghi công nhóm); cập nhật `Son2110/Son2110` Profile README. | Người đọc hiểu toàn bộ hệ thống & năng lực Cloud trong 30 giây. |

### 3.1 Chiến lược phát triển & kiểm thử cục bộ không cần tài khoản AWS

| Công cụ | Vai trò | Giấy phép / Tài khoản | Lý do lựa chọn / Giới hạn |
| :--- | :--- | :--- | :--- |
| **`pytest` + `moto` (`mock_aws`)** | Lớp 1: Unit test nhanh cho toàn bộ 24 Lambda & chạy PR CI | Apache 2.0 · Không cần account | Không tốn Docker overhead trên CI; mock in-memory tốt cho logic nghiệp vụ & kiểm thử lỗi biên. |
| **`aws/aws-emulator`** *(chính chủ AWS, `2026-11-11`)* | Lớp 2: Integration test SDK `boto3`/AWS CLI thật (`DynamoDB`, `Lambda`, `S3`, `SNS`, `EventBridge`, `SQS`) | **CC0 1.0** · Không cần AWS account | Sinh từ official AWS Smithy/API models, công bố fidelity `scores.json`, trả `501 Not Implemented` tường minh. Trên Windows chạy qua Docker (tự build Dockerfile tối giản). **Giới hạn:** in-memory có cap dung lượng, không kiểm chứng IAM policy phức tạp, Cognito OAuth/OIDC domain hay IoT Core mTLS/Shadow. |
| **`Eclipse Mosquitto`** | Lớp 2: MQTT broker cục bộ cho `iot_device_simulator.py` | EPL-2.0 · Không cần account | Nhẹ, chuẩn MQTT; thay thế broker của IoT Core khi phát triển/demo luồng `smart-office/{officeId}/{roomId}/telemetry` & `config` offline. |
| **LocalStack** *(không chọn làm mặc định)* | Không sử dụng làm mặc định | Unified image (2026) yêu cầu tài khoản + auth token; gói **Hobby** cấm thương mại | `DynamoDB` có ở gói free nhưng `Cognito` và `IoT Core` chủ yếu bị giới hạn ở gói trả phí (từ gói Base trở lên). |

> **Nguyên tắc an toàn:** Mọi đánh giá cuối cùng về IAM Least Privilege, Cognito JWT/OAuth, CloudFront caching và IoT Core mTLS X.509/Device Shadow vẫn phải thực hiện trên AWS thật trước khi vận hành production.

---

## 4. Lưu ý vận hành & Chi phí

- **Ước tính chi phí tham chiếu (môi trường Dev, 8 phòng gửi mỗi 2 phút):**
  - DynamoDB / Lambda / API Gateway / S3 / EventBridge / Cognito: **$0.00** (trong AWS Free Tier).
  - IoT Core: **~$0.18/tháng** · CloudWatch: **~$0.25/tháng** · SNS: **~$0.02/tháng** · CloudFront: **~$1.27/tháng**.
  - **Tổng cộng:** **~$1.81/tháng** (**~$21.72/năm**). Nguồn: [AWS FCJ Proposal](https://son2110.github.io/fcj-workshop/vi/2-proposal/).
- **Lưu ý bảo mật khi đồng bộ từ GitLab:** Không copy file `.env`, không giữ cứng Account ID, Region hay endpoint thật trong code/docs.

---

## 5. Nguồn tham chiếu & Ghi nhận (References & Attribution)

1. **GitLab `smart-office` (bản hoàn thiện tham chiếu của đồng đội):**  
   - URL: `https://gitlab.com/tranngockhiet22062005/smart-office`  
   - Branch / Commit đối chiếu: `main` @ `708aef83bc3f138627a218ca866b53367a58d967` (ngày `2025-12-12`)  
   - Phần tham chiếu: cấu trúc phân nhóm 22 Lambda (`auth/`, `crud/`, `iot/`, `read-only/`), `HandleTelemetry.py`, `StreamRoomConfig.py`, `DeleteRoomConfig.py`, `lambda/.gitlab-ci.yml`, `src/.gitlab-ci.yml`, dependencies `jszip`/`file-saver`.
2. **AWS First Cloud AI Journey (FCJ) Workshop & Proposal:**  
   - Repo: `https://github.com/Son2110/fcj-workshop`  
   - Live docs: `https://son2110.github.io/fcj-workshop/`  
   - Phần tham chiếu: đề xuất kiến trúc & ước tính chi phí (`content/2-Proposal/_index.vi.md`), hướng dẫn CloudFormation 10 stacks (`static/file/cloudformation/*.yaml`), EventBridge `AutomationSetup`/`AutomationHandler` (`content/5-Workshop/5.5-Event-Bridge/_index.vi.md`), SNS anomaly pattern (`content/5-Workshop/5.6-SNS/_index.vi.md`), IoT simulator (`static/file/iot-test/main.py`).
3. **GitHub `Son2110/AWS-Project`:**  
   - URL: `https://github.com/Son2110/AWS-Project`  
   - Branch đối chiếu: `origin/main` @ `26707e6` (`Merge pull request #1 from Son2110/feature/room-config`).
4. **AWS Emulator (công cụ giả lập AWS cục bộ chính thức):**  
   - URL: `https://github.com/aws/aws-emulator` (phát hành ngày `2026-11-11`, giấy phép `CC0-1.0`)  
   - Phần tham chiếu: chiến lược kiểm thử tích hợp cục bộ không cần tài khoản AWS, `AWS_ENDPOINT_URL`, đối chiếu fidelity `scores.json` và các giới hạn về IAM / capacity / protocol data-plane.
