# Software Requirements Specification (SRS) — Smart Office Management System

> **Trạng thái:** Draft / Engineering Specification Baseline  
> **Dự án:** `Son2110/AWS-Project`  
> **Ngày lập:** 2026-12-29  
> **Phụ thuộc:** [PRD.md](PRD.md) · [ARCHITECTURE_AND_GAP_ANALYSIS.md](ARCHITECTURE_AND_GAP_ANALYSIS.md)  
> **Nguồn đối chiếu:** GitLab `tranngockhiet22062005/smart-office` (`main` @ `708aef83bc3f138627a218ca866b53367a58d967`), `Son2110/fcj-workshop` (`static/file/cloudformation/*.yaml`, `content/5-Workshop/*`, `static/file/iot-test/main.py`).

> **Quy ước bảo mật:** Mọi ARN, Account ID và endpoint mẫu trong tài liệu này đều dùng placeholder (`<AWS_ACCOUNT_ID>`, `<AWS_REGION>`, `<API_GATEWAY_ID>`, `<IOT_ENDPOINT>`). Tuyệt đối không ghi giá trị thật hoặc thông tin xác thực vào repository.

---

## 1. Functional Requirements (FR-01 → FR-12)

### FR-01: Multi-Tenant Authentication & Account Recovery
- **Mô tả:** Cung cấp đầy đủ vòng đời xác thực cho tổ chức (`orgAlias`) thông qua Amazon Cognito User Pool và 8 hàm Lambda thuộc `lambda/auth/`.
- **Endpoints:** `POST /auth/signup`, `POST /auth/verify`, `POST /auth/resend-code`, `POST /auth/login`, `POST /auth/logout`, `POST /auth/forgot-password`, `POST /auth/confirm-forgot-password`, `POST /auth/change-temporary-password`.
- **Quy tắc nghiệp vụ:**
  - `orgAlias` phải duy nhất khi đăng ký tổ chức mới (kiểm tra trước trên `OfficeTable`).
  - Email được dùng làm username và xác thực bằng OTP qua Cognito (`AutoVerifiedAttributes: [email]`).
  - Đăng nhập trả về `id_token`, `access_token`, `refresh_token` và thông tin role/org; API Gateway Cognito Authorizer xác thực bằng `id_token`.
  - Hỗ trợ luồng `NEW_PASSWORD_REQUIRED` cho Manager lần đầu đăng nhập bằng mật khẩu tạm do Admin cấp.
- **Tiêu chí nghiệm thu (AC):**
  - Đăng ký trùng `orgAlias` trả HTTP `400` với thông báo rõ ràng.
  - Tài khoản chưa verify email không thể đăng nhập thành công.
  - Toàn bộ lỗi Cognito (`NotAuthorizedException`, `UsernameExistsException`, `CodeMismatchException`, `LimitExceededException`) được ánh xạ sang HTTP status và thông điệp an toàn, không lộ stack trace.

### FR-02: Role-Based Access Control (RBAC) & Tenant Isolation
- **Mô tả:** Tách biệt quyền hạn giữa **Admin** và **Manager** dựa trên Cognito Groups và cô lập dữ liệu nghiêm ngặt theo `orgAlias` / `officeId`.
- **Quy tắc nghiệp vụ:**
  - Nhóm `/admin/*` yêu cầu người gọi thuộc Cognito Group `Admin` (xác minh từ JWT claims `event['requestContext']['authorizer']['claims']` ở backend, không tin field `role` hoặc `orgAlias` từ request body/query).
  - Nhóm `/manager/*` chỉ cho phép user thuộc `Manager` hoặc `Admin` truy cập đúng `officeId` / `roomId` thuộc `orgAlias` của mình.
  - Request không có token hoặc token hết hạn trả `401`; sai role hoặc truy cập chéo tenant trả `403`.
- **AC:**
  - Manager gọi API tạo/xóa Office (`/admin/*`) bị từ chối `403`.
  - Admin hoặc Manager tổ chức A gọi đọc/sửa/xóa tài nguyên của tổ chức B bị từ chối `403`.

### FR-03: Office & Manager Management CRUD
- **Mô tả:** Quản lý danh sách văn phòng và tài khoản quản lý tương ứng trong cùng một tổ chức.
- **Endpoints:**
  - `POST /admin/office-with-manager` (`CreateOfficeAndManager`)
  - `GET /admin/list-office-and-manager` (`ListOfficeAndManager`)
  - `GET /admin/office-detail` (`GetOfficeDetail`)
  - `PUT /admin/update-office-and-manager` (`UpdateOfficeAndManager`)
  - `DELETE /admin/delete-office-and-manager` (`DeleteOfficeAndManager` — hỗ trợ `action`: `DELETE_OFFICE` | `DELETE_MANAGER`)
  - `PUT /admin/profile-update` (`UpdateProfile`) *(lưu ý: rà soát cho phép cả Admin/Manager cập nhật hồ sơ của chính mình với kiểm tra `sub` từ JWT)*
- **Quy tắc nghiệp vụ:**
  - Bản ghi Office lưu trên `OfficeTable` với `PK = orgAlias`, `SK = OFFICE#<officeId>` (bản ghi organization gốc không được trả trong danh sách Office).
  - Tạo Office + Manager phải xử lý lỗi nguyên tử/bù trừ (rollback nếu tạo Cognito user thành công nhưng ghi DynamoDB thất bại hoặc ngược lại).
  - Khi xóa Office, kiểm tra không để sót bản ghi liên quan mồ côi (hoặc chặn xóa nếu còn Room đang hoạt động / hỗ trợ cascade rõ ràng).
- **AC:** CRUD đầy đủ, phản hồi chuẩn JSON (chuyển đổi `Decimal` của DynamoDB sang `int`/`float`).

### FR-04: Room & AWS IoT Thing Provisioning Lifecycle
- **Mô tả:** Tạo và xóa phòng kèm cấp phát/thu hồi toàn bộ danh tính thiết bị trên AWS IoT Core.
- **Endpoints:** `POST /manager/create-room-config` (`CreateRoomConfig`), `DELETE /manager/delete-room-config` (`DeleteRoomConfig`).
- **Quy tắc nghiệp vụ — Tạo phòng:**
  1. Kiểm tra `officeId`, `roomId` hợp lệ và chưa tồn tại trong `RoomConfigTable`.
  2. Lấy `officeName` từ `OfficeTable` (nếu có `orgAlias`), chuẩn hóa ký tự không dấu/không khoảng trắng để đặt `thingName` hợp lệ theo regex IoT Core (`[a-zA-Z0-9:_-]+`).
  3. Tạo IoT Thing → gọi `create_keys_and_certificate(setAsActive=True)` → attach IoT Policy → attach principal vào Thing → ghi bản ghi khởi tạo vào `RoomConfigTable` (có cơ chế rollback tài nguyên IoT nếu ghi DB lỗi).
  4. Trả về `certificatePem`, `privateKey`, `thingName`, `iotEndpoint` **đúng 1 lần duy nhất** để frontend đóng gói ZIP tải về; **tuyệt đối không lưu `privateKey` vào DynamoDB hay CloudWatch Logs**.
- **Quy tắc nghiệp vụ — Xóa phòng:**
  1. Xác minh quyền sở hữu `officeId`/`roomId`.
  2. Dọn sạch EventBridge schedule rules (`Room_{roomId}_Auto_ON`, `Room_{roomId}_Auto_OFF`) nếu tồn tại.
  3. Thu hồi IoT theo đúng thứ tự AWS bắt buộc: `list_thing_principals` → `detach_thing_principal` → `list_attached_policies` → `detach_policy` → `update_certificate(INACTIVE)` → `delete_certificate` → `delete_thing`.
  4. Xóa bản ghi trên `RoomConfigTable`.
- **AC:** Không còn Thing hoặc Certificate mồ côi sau khi xóa phòng; `privateKey` không xuất hiện trong DB hay logs.

### FR-05: Room Listing, Detail & AWS IoT Device Shadow Integration
- **Mô tả:** Hiển thị danh sách phòng và chi tiết cấu hình kết hợp trạng thái kết nối thực tế từ AWS IoT Device Shadow.
- **Endpoints:** `GET /manager/list-room` (`ListRoom`), `GET /manager/config-room` (`GetRoomConfig`).
- **Quy tắc nghiệp vụ:**
  - Hợp nhất dữ liệu cấu hình từ `RoomConfigTable` với `iot-data.get_thing_shadow(thingName)` để đọc `state.reported.deviceStatus` (`ON`/`OFF`) và `state.reported.connectionStatus` (`ONLINE`/`OFFLINE`).
  - Nếu Thing chưa có shadow hoặc lỗi API IoT, fallback an toàn về `{"deviceStatus": "OFF", "connectionStatus": "OFFLINE"}` và ghi log mức `WARN`.
  - Truy vấn danh sách phòng theo `officeId` phải sử dụng **GSI `officeId-roomId-index`** (tránh `table.scan`).
- **AC:** Trả đầy đủ danh sách phòng cùng trạng thái `ONLINE`/`OFFLINE`, `ON`/`OFF` và `iotEndpoint` để hiển thị trên UI.

### FR-06: Remote Configuration Update & DynamoDB Streams → MQTT Push
- **Mô tả:** Cho phép Manager cập nhật tham số điều khiển phòng và tự động đẩy xuống thiết bị biên theo hướng sự kiện.
- **Thành phần:** `POST /manager/config-room` (`UpdateRoomConfig`) + `RoomConfigTable` Stream (`NEW_IMAGE`) + `StreamRoomConfig` Lambda.
- **Whitelist trường được phép cập nhật (9 trường):**
  - `temperatureMode`, `humidityMode`, `lightMode` (`"auto"` | `"manual"`)
  - `targetTemperature` (số thực, ví dụ `16.0–35.0` °C)
  - `targetHumidity` (số thực, ví dụ `20.0–95.0` %)
  - `targetLight` (số nguyên, `>= 0` lux)
  - `autoOnTime`, `autoOffTime` (định dạng `HH:MM`, `00:00–23:59`, múi giờ `Asia/Ho_Chi_Minh`)
  - `autoControl` (`"ON"` | `"OFF"`)
- **Quy tắc nghiệp vụ:**
  - `UpdateRoomConfig` chỉ chấp nhận 9 trường whitelist, validate kiểu/miền giá trị, cập nhật `updatedAt` (ISO-8601 UTC hoặc epoch UTC).
  - `StreamRoomConfig` lắng nghe `INSERT`/`MODIFY` trên `RoomConfigTable` Stream, bỏ qua event nếu chỉ thay đổi telemetry mới nhất (để tránh vòng lặp phản hồi vô tận khi `HandleTelemetry` cập nhật `RoomConfig`!), chỉ publish MQTT QoS 1 khi có thay đổi cấu hình điều khiển.
- **AC:** Cập nhật `targetTemperature` trên web làm thiết bị simulator nhận được message MQTT tương ứng trong vài giây mà không tạo vòng lặp stream.

### FR-07: IoT Telemetry Ingestion & Sensor History Query
- **Mô tả:** Tiếp nhận dữ liệu cảm biến từ AWS IoT Core Topic Rule, lưu lịch sử theo chuỗi thời gian và cung cấp API truy vấn biểu đồ.
- **Thành phần:** AWS IoT Topic Rule SQL + `HandleTelemetry` Lambda + `GET /manager/sensor-data` (`GetData`).
- **Quy tắc nghiệp vụ:**
  - Topic Rule trích xuất `officeId = topic(2)`, `roomId = topic(3)` và truyền payload vào `HandleTelemetry`.
  - Ghi bản ghi vào `RoomLogTable` (`PK = roomId`, `SK = timestamp` Unix epoch giây UTC) kèm `expireAt = timestamp + 2592000` (TTL **30 ngày**), chuyển float sang `Decimal`.
  - Cập nhật trạng thái hiện tại (`lastActivity`, `currentTemperature`, `currentHumidity`, `currentLight` nếu có) lên `RoomConfigTable`.
  - `GetData` query `RoomLogTable` theo `roomId`, `ScanIndexForward = False` (mới nhất trước), `limit` mặc định `50`, giới hạn trần `<= 500` để bảo vệ chi phí đọc.
- **AC:** Payload thiếu `roomId` hoặc sai kiểu số bị từ chối an toàn, không làm crash batch; dữ liệu lịch sử hiển thị đúng trên biểu đồ Recharts và tự động hết hạn sau 30 ngày qua TTL.

### FR-08: Scheduled Automation via DynamoDB Streams & EventBridge
- **Mô tả:** Tự động hóa bật/tắt thiết bị phòng hàng ngày theo giờ cấu hình (`UTC+7`).
- **Thành phần:** `lambda/automation/AutomationSetup.py` + `lambda/automation/AutomationHandler.py` + Amazon EventBridge Rules.
- **Quy tắc nghiệp vụ:**
  - `AutomationSetup` đọc `NewImage` từ `RoomConfigTable` Stream:
    - Khi `autoControl == "ON"`: quy đổi `autoOnTime` / `autoOffTime` (`HH:MM`, `UTC+7`) sang UTC (`utc_hour = (hour - 7) % 24`), tạo/cập nhật rule `Room_{roomId}_Auto_ON` và `Room_{roomId}_Auto_OFF` với `ScheduleExpression = cron(M H * * ? *)`, target là `AutomationHandler` kèm JSON input `{"roomId", "officeId", "command": "ON|OFF", "source": "Scheduled_Event"}`.
    - Khi `autoControl == "OFF"` hoặc `eventName == "REMOVE"`: vô hiệu hóa (`disable_rule`) hoặc xóa (`remove_targets` + `delete_rule`) rule tương ứng để tránh trigger rác và vượt quota rule.
  - `AutomationHandler` kiểm tra `roomId`, `officeId`, `command`, publish lệnh MQTT QoS 1 `{"command": "SET_STATE", "value": "ON|OFF", "triggeredBy": "Schedule"}`. Nếu `iot-data.publish` lỗi phải `raise` exception để EventBridge kích hoạt Retry/DLQ.
- **AC:** Quy đổi chính xác trường hợp qua ngày (ví dụ `06:30 UTC+7` → `23:30 UTC`); tắt `autoControl` không còn lịch chạy ngầm.

### FR-09: Sensor Anomaly Detection & SNS Email Alerting
- **Mô tả:** Phát hiện thông số môi trường vượt ngưỡng và gửi cảnh báo email qua Amazon SNS thông qua EventBridge.
- **Quy tắc nghiệp vụ:**
  - Khi nhận telemetry có `status == "ON"` (tránh cảnh báo giả khi thiết bị gửi giá trị `0` lúc `OFF`), `HandleTelemetry` kiểm tra ngưỡng cấu hình (ví dụ: mặc định `temperature > targetTemperature + 5°C` hoặc ngoài khoảng `[10, 40]°C`; `humidity` ngoài `[20, 85]%`).
  - Phát sự kiện lên EventBridge với `Source = "com.smartoffice.iot"`, `DetailType = "sensor.anomaly"`, `Detail` gồm `officeId`, `roomId`, `metric`, `value`, `threshold`, `timestamp`.
  - Áp dụng **cooldown chống spam** (ví dụ lưu `lastAlertAt` theo `roomId#metric` trong DynamoDB hoặc bộ nhớ có TTL, mặc định 15 phút).
  - EventBridge Rule định tuyến pattern `{"source": ["com.smartoffice.iot"], "detail-type": ["sensor.anomaly"]}` tới SNS Topic có subscription email (xác nhận opt-in trước khi nhận mail).
- **AC:** Telemetry vượt ngưỡng kích hoạt đúng 1 email cảnh báo trong cửa sổ cooldown; thiết bị `OFF` không phát cảnh báo giả.

### FR-10: Web Management Console (Frontend SPA)
- **Công nghệ:** React 19, Vite 6, Tailwind CSS v4, React Router 7 (`HashRouter` cho S3/CloudFront static hosting hoặc `BrowserRouter` kèm CloudFront custom error response), Recharts 3, `jszip`, `file-saver`, `react-icons`.
- **Routes bắt buộc:** `/` (`LandingPage` / `LandingRedirect`), `/login`, `/signup`, `/forgot-password`, `/admin` (Admin), `/office/:officeId` (Admin), `/dashboard` (Manager), `/room/:roomId` (Manager), fallback `* → /`.
- **Yêu cầu UX/A11y:**
  - Chuyển đổi Dark/Light theme (`ThemeContext`).
  - Mọi màn hình gọi API phải có đủ trạng thái **loading / empty / error / retry**.
  - Hiển thị rõ đơn vị đo (`°C`, `%`, `lux`), múi giờ `Asia/Ho_Chi_Minh` và thời điểm cập nhật gần nhất (`lastActivity`).
  - Không hardcode `API_BASE_URL`; đọc hoàn toàn từ `import.meta.env.VITE_API_BASE_URL`.
- **AC:** `npm run lint` và `npm run build` pass; tải được ZIP chứng chỉ IoT trên trình duyệt; bảo vệ route bằng `ProtectedRoute`.

### FR-11: Infrastructure as Code (IaC) & Multi-Environment Provisioning
- **Mô tả:** Toàn bộ tài nguyên AWS được định nghĩa bằng code, hỗ trợ tách môi trường `dev` / `prod` và tagging quản trị chi phí (`Project=SmartOffice`, `Environment=<env>`).
- **Tài nguyên bắt buộc:**
  - S3 static website bucket (private + CloudFront OAC) & CloudFront Distribution (HTTPS redirect).
  - Cognito User Pool + Web App Client (`GenerateSecret: false`).
  - 4 bảng DynamoDB (`Office`, `Manager`, `RoomConfig` kèm Stream `NEW_IMAGE` + GSI, `RoomLog` kèm TTL `expireAt`).
  - 24 hàm Lambda (8 auth, 4 crud, 5 iot, 5 read-only, 2 automation) + IAM execution roles least-privilege + CloudWatch Log Groups có retention.
  - API Gateway REST API + Cognito Authorizer + Gateway Responses CORS + Stage throttling.
  - AWS IoT Core Policy + Telemetry Topic Rule + SQS DLQ.
  - Amazon EventBridge Rule cho anomaly (`com.smartoffice.iot` / `sensor.anomaly`) + Amazon SNS Topic & Email Subscription parameter.
  - AWS Budgets cảnh báo **$5.00/tháng** (ngưỡng 80% và 100%).
- **Khuyến nghị công cụ:** **Terraform** (ưu tiên hàng đầu cho CV Full-Stack + Cloud) hoặc gộp bộ **10 CloudFormation templates** từ FCJ Workshop bổ sung phần còn thiếu (EventBridge, SNS, DeleteRoomConfig, Automation Lambdas).

### FR-12: Automated Testing, Zero-AWS-Account Local Testing, CI/CD & Observability
- **Mô hình kiểm thử cục bộ 2 lớp (không cần tài khoản AWS khi phát triển):**
  - **Lớp 1 — Unit Tests & PR CI (bắt buộc):** `pytest` + `moto` (`mock_aws`) kiểm thử cô lập trong bộ nhớ cho toàn bộ 24 Lambda (RBAC `403`, tenant isolation, whitelist 9 trường, TTL `expireAt`, quy đổi cron `UTC+7 → UTC`, dọn IoT Thing/Cert, anomaly cooldown) — chạy nhanh trên GitHub Actions, không cần Docker nặng.
  - **Lớp 2 — Local Integration & Demo (tùy chọn cục bộ):**
    - **`aws/aws-emulator`** (`https://github.com/aws/aws-emulator`, mã nguồn mở chính chủ AWS, CC0 1.0, viết bằng Rust, phát hành `2026-11-11`): chạy qua Docker trên Windows/macOS/Linux (mặc định HTTPS `127.0.0.1:9297`, trỏ SDK `boto3`/AWS CLI bằng biến `AWS_ENDPOINT_URL`) để kiểm thử hình dạng request/response và mã lỗi thật cho các dịch vụ hỗ trợ tốt (`DynamoDB`, `Lambda`, `S3`, `SNS`, `EventBridge`, `SQS`). Phải đối chiếu fidelity `scores.json` theo từng release và xử lý tường minh mã `501 Not Implemented` nếu gặp operation chưa hỗ trợ. *(Lưu ý: hiện AWS chưa phát hành prebuilt Docker image chính thức nên cần build từ `Dockerfile` tối giản.)*
    - **`Eclipse Mosquitto`** (Docker): giả lập MQTT broker cục bộ cho luồng `smart-office/{officeId}/{roomId}/telemetry` & `config` khi chạy thử `simulator/iot_device_simulator.py`.
- **Ranh giới kiểm chứng bắt buộc (Local vs Live AWS):** `aws/aws-emulator` lưu trạng thái in-memory (có giới hạn dung lượng, ví dụ S3 64 MiB/bucket, 1.000 objects/bucket) và **không** thay thế việc kiểm chứng bảo mật IAM policy / resource policy phức tạp, `Cognito` OAuth/OIDC domain, `CloudFront` edge caching, hay `IoT Core` mTLS X.509 & Device Shadow trên AWS thật trước khi triển khai live.
- **Frontend checks:** `eslint`, `vite build`, smoke check cấu hình env.
- **CI/CD (GitHub Actions):**
  - Chạy trên PR & push: `gitleaks` (chặn secret), `pytest` (`moto`), `eslint`, `vite build`, `terraform fmt -check && terraform validate` (hoặc `cfn-lint`).
  - Deploy (chỉ nhánh `main` sau khi có phê duyệt): dùng **AWS OIDC (`aws-actions/configure-aws-credentials`)** — không lưu AWS Access Key dài hạn trong GitHub Secrets.
- **Observability:** Structured JSON logging (kèm `requestId`, `orgAlias`, `officeId`, `roomId`), CloudWatch Alarms cho Lambda `Errors > 0` và API Gateway `5XXError`.

---

## 2. Non-Functional Requirements (NFR-01 → NFR-08)

| ID | Hạng mục | Yêu cầu cụ thể |
| :--- | :--- | :--- |
| **NFR-01** | **Security & Compliance** | CORS allowlist từ env `ALLOWED_ORIGINS` (thay `*`). Cognito Password Policy tối thiểu 8 ký tự, bắt buộc hoa/thường/số/ký tự đặc biệt. IAM Least Privilege (thu hẹp ARN cụ thể thay `Resource: "*"`). mTLS X.509 cho mọi kết nối MQTT. Tuyệt đối không commit `.env`, private key hoặc token. |
| **NFR-02** | **Performance & Scalability** | DynamoDB `PAY_PER_REQUEST`. Thêm GSI `officeId-roomId-index` trên `RoomConfigTable` (loại bỏ `Scan`). API Gateway throttling (ví dụ burst 50, rate 25 req/s cho Dev). Warm Lambda p95 `< 500ms`. CloudFront caching tối ưu cho static bundle. |
| **NFR-03** | **Reliability & Resilience** | Bật SQS DLQ + retry giới hạn cho các trigger bất đồng bộ (IoT Rule, DynamoDB Streams, EventBridge). Thiết bị IoT cấu hình MQTT Last Will & Testament (LWT) cập nhật `connectionStatus = "OFFLINE"` khi rớt mạng đột ngột. |
| **NFR-04** | **Cost Control** | Ngân sách môi trường Dev `≤ $2.00/tháng` (ước tính tham chiếu **$1.81/tháng** trong Free Tier). DynamoDB TTL 30 ngày cho `RoomLog`, CloudWatch Logs retention 14 ngày (Dev) / 30 ngày (Prod), AWS Budgets alert ở ngưỡng 80%/100% của **$5.00**. |
| **NFR-05** | **Observability** | Mọi Lambda xuất log JSON có cấu trúc gồm `level`, `action`, `requestId`, `orgAlias`, `officeId`, `roomId`, `durationMs`. Che/lược bỏ `password`, `id_token`, `access_token`, `privateKey`, `otp`. |
| **NFR-06** | **MQTT Topic Standardization** | **Chuẩn hóa bắt buộc:** thống nhất **1 quy ước topic duy nhất** trên IoT Policy, Topic Rule, `StreamRoomConfig`, `AutomationHandler` và Simulator:<br>• Telemetry (Device → Cloud): **`smart-office/{officeId}/{roomId}/telemetry`**<br>• Config / Command (Cloud → Device): **`smart-office/{officeId}/{roomId}/config`**<br>• Shadow: **`$aws/things/{thingName}/shadow/update`**<br>*(Khắc phục lỗi lệch giữa `smart-office/.../command` trong CloudFormation cũ và `office/.../room/.../config` trong code/simulator cũ.)* |
| **NFR-07** | **Maintainability** | Tổ chức mã nguồn theo domain: `lambda/auth/`, `lambda/crud/`, `lambda/iot/`, `lambda/read-only/`, `lambda/automation/`, và module dùng chung `lambda/common/` (response/CORS helper, `DecimalEncoder`, JWT claim extraction, structured logger). |
| **NFR-08** | **Portability & Reproducibility** | Có `.env.example`, hướng dẫn triển khai & dọn tài nguyên (`destroy`) đầy đủ, kịch bản mô phỏng `simulator/iot_device_simulator.py` chạy được bằng biến môi trường / CLI args (không hardcode cert path hay ID). Mọi `boto3` client và MQTT client phải hỗ trợ ghi đè endpoint qua env (`AWS_ENDPOINT_URL`, `MQTT_BROKER_URL`) kèm cấu hình Docker local (`aws/aws-emulator` + `Eclipse Mosquitto`) để code/test offline không cần tài khoản AWS. |

---

## 3. API Contract Matrix (19 REST Endpoints)

| Nhóm | Method | Path | Auth | Role | Lambda Handler | Mô tả ngắn |
| :--- | :---: | :--- | :---: | :---: | :--- | :--- |
| **Auth** | `POST` | `/auth/signup` | NONE | Public | `auth/Signup.py` | Đăng ký Admin & tổ chức (`orgAlias` duy nhất) |
| **Auth** | `POST` | `/auth/verify` | NONE | Public | `auth/VerifySignup.py` | Xác thực mã OTP email sau đăng ký |
| **Auth** | `POST` | `/auth/resend-code` | NONE | Public | `auth/ResendCode.py` | Gửi lại mã xác thực Cognito |
| **Auth** | `POST` | `/auth/login` | NONE | Public | `auth/Login.py` | Đăng nhập, trả token (`id_token`, `access_token`, `refresh_token`) |
| **Auth** | `POST` | `/auth/logout` | Cognito* | Any | `auth/Logout.py` | Global sign-out (thu hồi access token) |
| **Auth** | `POST` | `/auth/forgot-password` | NONE | Public | `auth/ForgotPassword.py` | Khởi tạo luồng quên mật khẩu |
| **Auth** | `POST` | `/auth/confirm-forgot-password` | NONE | Public | `auth/ConfirmPassword.py` | Xác nhận OTP & đặt mật khẩu mới |
| **Auth** | `POST` | `/auth/change-temporary-password` | NONE | Public | `auth/ChangeTemporaryPassword.py` | Hoàn tất challenge `NEW_PASSWORD_REQUIRED` |
| **Admin** | `POST` | `/admin/office-with-manager` | Cognito | Admin | `crud/CreateOfficeAndManager.py` | Tạo Office + tài khoản Manager |
| **Admin** | `GET` | `/admin/list-office-and-manager` | Cognito | Admin | `read-only/ListOfficeAndManager.py` | Liệt kê Office kèm Manager theo `orgAlias` |
| **Admin** | `GET` | `/admin/office-detail` | Cognito | Admin | `read-only/GetOfficeDetail.py` | Chi tiết Office và Manager |
| **Admin** | `PUT` | `/admin/update-office-and-manager` | Cognito | Admin | `crud/UpdateOfficeAndManager.py` | Cập nhật Office / Manager |
| **Admin** | `DELETE` | `/admin/delete-office-and-manager` | Cognito | Admin | `crud/DeleteOfficeAndManager.py` | Xóa Office hoặc Manager (`action`) |
| **Admin** | `PUT` | `/admin/profile-update` | Cognito | Admin/Self | `crud/UpdateProfile.py` | Cập nhật hồ sơ người dùng hiện tại |
| **Manager** | `GET` | `/manager/list-room` | Cognito | Manager/Admin | `read-only/ListRoom.py` | Danh sách phòng + trạng thái từ IoT Shadow |
| **Manager** | `GET` | `/manager/config-room` | Cognito | Manager/Admin | `read-only/GetRoomConfig.py` | Cấu hình chi tiết phòng + IoT Shadow |
| **Manager** | `POST` | `/manager/config-room` | Cognito | Manager/Admin | `iot/UpdateRoomConfig.py` | Cập nhật 9 trường cấu hình whitelist |
| **Manager** | `GET` | `/manager/sensor-data` | Cognito | Manager/Admin | `read-only/GetData.py` | Lịch sử telemetry mới nhất (`limit` mặc định 50, tối đa 500) |
| **Manager** | `POST` | `/manager/create-room-config` | Cognito | Manager/Admin | `iot/CreateRoomConfig.py` | Tạo phòng + cấp phát IoT Thing/Cert/Policy |
| **Manager** | `DELETE` | `/manager/delete-room-config` | Cognito | Manager/Admin | `iot/DeleteRoomConfig.py` | Xóa phòng + thu hồi Cert/Policy/Thing/Rules |

> \* Ghi chú: Ở template CloudFormation cũ, `/auth/logout` đặt `AuthorizationType: NONE` nhưng frontend có gửi `Bearer <id_token>`; bản hardening chuyển sang yêu cầu `CognitoAuthorizer` (hoặc xác thực token hợp lệ) cho `/auth/logout`. Tổng cộng: **20 method-path** trên **19 đường dẫn resource** (`/manager/config-room` dùng chung cho `GET` và `POST`).

---

## 4. Data Model & Event Contracts

### 4.1 Amazon DynamoDB Schema (4 bảng, `PAY_PER_REQUEST`)

| Bảng | Partition Key (PK) | Sort Key (SK) | Tính năng đặc biệt | Thuộc tính chính |
| :--- | :--- | :--- | :--- | :--- |
| **`OfficeTable`** | `orgAlias` (`S`) | `entityId` (`S`) | Single-table pattern (`entityId = "organization"` hoặc `"OFFICE#<officeId>"`) | `name`, `address`, `officeId`, `managerId`, `createdAt`, `updatedAt` |
| **`ManagerTable`** | `orgAlias` (`S`) | `userId` (`S`) | Mapping nhanh Manager ↔ Office trong cùng tổ chức | `email`, `fullName`, `phone`, `officeId`, `role`, `status`, `createdAt` |
| **`RoomConfigTable`** | `roomId` (`S`) | `officeId` (`S`) | **DynamoDB Stream:** `NEW_IMAGE`<br>**GSI mới:** `officeId-roomId-index` (PK `officeId`, SK `roomId`) | `orgAlias`, `thingName`, `temperatureMode`, `humidityMode`, `lightMode`, `targetTemperature`, `targetHumidity`, `targetLight`, `autoOnTime`, `autoOffTime`, `autoControl`, `lastActivity`, `currentTemperature`, `currentHumidity`, `currentLight` |
| **`RoomLogTable`** | `roomId` (`S`) | `timestamp` (`N`) | **TTL:** `expireAt` (30 ngày sau `timestamp`) | `officeId`, `temperature`, `humidity`, `light`, `status`, `raw_data`, `expireAt` |

### 4.2 MQTT & Device Shadow Contracts

#### Telemetry (`smart-office/{officeId}/{roomId}/telemetry` — Device → Cloud)
```json
{
  "roomId": "room-101",
  "officeId": "office-hcm",
  "temperature": 25.4,
  "humidity": 58.2,
  "light": 320,
  "status": "ON",
  "timestamp": 1767000000
}
```

#### Config Push (`smart-office/{officeId}/{roomId}/config` — Cloud → Device, QoS 1)
```json
{
  "temp": 24.5,
  "tempMode": "auto",
  "hum": 55.0,
  "humidMode": "auto",
  "light": 350,
  "lightMode": "manual",
  "autoControl": "ON"
}
```

#### Scheduled Command (`smart-office/{officeId}/{roomId}/config` — EventBridge → Device, QoS 1)
```json
{
  "command": "SET_STATE",
  "value": "ON",
  "triggeredBy": "Schedule"
}
```

#### Device Shadow `state.reported` & LWT (`$aws/things/{thingName}/shadow/update`)
```json
{
  "state": {
    "reported": {
      "deviceStatus": "ON",
      "connectionStatus": "ONLINE",
      "timestamp": 1767000000
    }
  }
}
```
> **LWT Payload** (khi mất kết nối đột ngột): `{"state":{"reported":{"connectionStatus":"OFFLINE"}}}`.

### 4.3 EventBridge Event Contracts

#### Scheduled Automation Target Input (`Room_{roomId}_Auto_ON/OFF`)
```json
{
  "roomId": "room-101",
  "officeId": "office-hcm",
  "command": "ON",
  "source": "Scheduled_Event"
}
```

#### Sensor Anomaly Event (`com.smartoffice.iot` / `sensor.anomaly` → SNS Topic)
```json
{
  "source": "com.smartoffice.iot",
  "detail-type": "sensor.anomaly",
  "detail": {
    "orgAlias": "acme-vn",
    "officeId": "office-hcm",
    "roomId": "room-101",
    "metric": "temperature",
    "value": 36.8,
    "threshold": 31.0,
    "unit": "C",
    "timestamp": 1767000000
  }
}
```
