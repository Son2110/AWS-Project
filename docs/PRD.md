# Product Requirements Document (PRD) — Smart Office Management System

> **Trạng thái:** Draft / Specification Baseline (phục vụ chuẩn hóa & nâng cấp `Son2110/AWS-Project` theo định hướng Full-Stack + Cloud)  
> **Dự án:** `Son2110/AWS-Project` (Smart Office — AWS Serverless IoT Management Console)  
> **Ngày lập:** 2026-12-29  
> **Nguồn tham chiếu đã kiểm chứng:**
> - Repository hiện tại: `https://github.com/Son2110/AWS-Project` (nhánh `origin/main` @ `26707e6`)
> - Repository hoàn thiện tham chiếu (GitLab): `https://gitlab.com/tranngockhiet22062005/smart-office` (nhánh `main` @ `708aef83bc3f138627a218ca866b53367a58d967`)
> - Hồ sơ đề xuất & Workshop AWS FCJ: `Son2110/fcj-workshop` (`content/2-Proposal/_index.vi.md`, `content/5-Workshop/*`, `static/file/cloudformation/*.yaml`, `static/file/iot-test/main.py`)

---

## 1. Tổng quan sản phẩm & Tuyên bố vấn đề

### 1.1 Bối cảnh & Vấn đề hiện tại
Việc quản lý môi trường tại nhiều văn phòng / phòng nghiên cứu truyền thống gặp 4 hạn chế lớn:
1. **Thiếu khả năng quan sát thời gian thực:** Quản lý không nắm được tức thời các chỉ số nhiệt độ, độ ẩm, ánh sáng và tình trạng thiết bị (`ONLINE`/`OFFLINE`, `ON`/`OFF`) từng phòng.
2. **Phụ thuộc thao tác thủ công:** Kiểm tra, bật/tắt hoặc điều chỉnh thông số phòng phải thực hiện tại chỗ hoặc theo lịch cứng cố định (ví dụ 08:00–17:00), gây lãng phí năng lượng khi phòng không sử dụng.
3. **Khó mở rộng đa văn phòng / đa tổ chức:** Thiếu nền tảng tập trung hỗ trợ phân quyền theo mô hình đa tổ chức (multi-tenant) để quản lý nhiều chi nhánh, nhiều người phụ trách và hàng chục thiết bị IoT cùng lúc.
4. **Chưa có cảnh báo chủ động:** Khi thông số môi trường vượt ngưỡng bất thường, không có cơ chế phát hiện và thông báo tự động qua email cho người vận hành.

### 1.2 Giải pháp đề xuất
**Smart Office Management System** là nền tảng **AWS Serverless + IoT** hoàn chỉnh kết hợp **React Management Console**, cho phép:
- Tiếp nhận dữ liệu cảm biến MQTT bảo mật mTLS X.509 qua **AWS IoT Core**.
- Xử lý nghiệp vụ hoàn toàn phi máy chủ bằng **AWS Lambda (Python)** và **Amazon API Gateway (REST API)** tích hợp **Amazon Cognito Authorizer**.
- Lưu trữ cấu hình, lịch sử cảm biến (có TTL tự động dọn dữ liệu) và phân cấp tổ chức trên **Amazon DynamoDB** (`PAY_PER_REQUEST`).
- Đẩy cấu hình từ xa và tự động hóa bật/tắt theo lịch qua **DynamoDB Streams → Lambda → Amazon EventBridge → IoT Core MQTT**.
- Phát hiện bất thường môi trường và gửi cảnh báo email qua **EventBridge → Amazon SNS**.
- Phân phối giao diện web tĩnh tốc độ cao trên **Amazon S3 + CloudFront**.

---

## 2. Đối tượng người dùng (Personas) & Mô hình Multi-Tenant

### 2.1 Phân cấp dữ liệu Multi-Tenant
```text
Organization (orgAlias)
 └── Office (officeId)
      ├── Manager (userId / Cognito User)
      └── Room (roomId)
           └── AWS IoT Thing (X.509 Certificate + IoT Policy + Device Shadow)
```

### 2.2 Các tác nhân chính (Actors)
| Tác nhân | Mô tả | Phạm vi quyền hạn |
| :--- | :--- | :--- |
| **Organization Admin** | Quản trị viên đại diện một tổ chức/công ty (`orgAlias`). | Đăng ký tổ chức mới, quản lý toàn bộ Office & Manager trong `orgAlias` của mình, cập nhật hồ sơ cá nhân. |
| **Office Manager** | Người phụ trách vận hành một hoặc nhiều văn phòng thuộc tổ chức. | Đổi mật khẩu lần đầu (nếu được tạo từ Admin), khởi tạo/xóa Room & chứng chỉ IoT, giám sát telemetry/Shadow, cập nhật thông số mục tiêu và lịch tự động hóa. |
| **IoT Edge Hub** *(ESP32 / Python Simulator)* | Thiết bị biên đặt tại từng phòng (mô phỏng bằng `awscrt`/`awsiot` Python SDK trong phạm vi đồ án/demo). | Kết nối AWS IoT Core bằng mTLS X.509, gửi telemetry định kỳ, cập nhật Device Shadow `reported` + LWT (`OFFLINE`), nhận và thực thi lệnh cấu hình MQTT. |

---

## 3. Hành trình người dùng cốt lõi (Core User Journeys)

### UJ-01: Đăng ký tổ chức & Xác thực tài khoản
- **Mục tiêu:** Admin tạo không gian tổ chức mới (`orgAlias` duy nhất); Admin & Manager đăng nhập an toàn vào đúng khu vực quyền hạn.
- **Luồng chính:** Đăng ký (`/signup`) → xác thực mã OTP qua email Cognito → đăng nhập (`/login`) → hệ thống điều hướng `/admin` (Admin) hoặc `/dashboard` (Manager). Hỗ trợ gửi lại mã xác thực, quên mật khẩu/đặt lại mật khẩu (`/forgot-password`), đổi mật khẩu tạm cho Manager mới được cấp, và đăng xuất toàn cục.

### UJ-02: Quản lý Văn phòng & Manager (Admin)
- **Mục tiêu:** Admin khởi tạo và vận hành danh sách chi nhánh văn phòng kèm tài khoản người quản lý.
- **Luồng chính:** Từ `/admin`, Admin tạo Office + tài khoản Manager đi kèm → xem chi tiết tại `/office/:officeId` → cập nhật thông tin Office/Manager → xóa Office hoặc Manager (action `DELETE_OFFICE` / `DELETE_MANAGER`) → cập nhật hồ sơ Admin.

### UJ-03: Khởi tạo Phòng & Vòng đời Thiết bị IoT (Manager)
- **Mục tiêu:** Tự động hóa việc cấp phát danh tính IoT bảo mật cho phòng mới mà không cần truy cập AWS Console.
- **Luồng chính:** Từ `/dashboard`, Manager tạo Room mới → backend tạo bản ghi `RoomConfig`, tạo AWS IoT Thing, sinh cặp khóa & chứng chỉ X.509, gắn IoT Policy → trả chứng chỉ về trình duyệt đúng **1 lần duy nhất** để đóng gói ZIP (`device-cert.pem.crt`, `private.pem.key`, `AmazonRootCA1.pem`) tải về bằng `jszip` + `file-saver`. Khi xóa Room, backend thu hồi & gỡ policy, vô hiệu hóa/xóa certificate, xóa Thing và bản ghi DynamoDB.

### UJ-04: Giám sát thời gian thực & Điều khiển cấu hình từ xa
- **Mục tiêu:** Theo dõi điều kiện phòng và áp dụng cấu hình mục tiêu tức thời từ xa.
- **Luồng chính:** Manager mở `/dashboard` xem trạng thái `ONLINE`/`OFFLINE` và `ON`/`OFF` (lấy từ AWS IoT Device Shadow + cơ chế MQTT Last Will & Testament). Tại `/room/:roomId`, Manager xem biểu đồ lịch sử Recharts (nhiệt độ, độ ẩm, ánh sáng từ `RoomLog`), chỉnh `targetTemperature`, `targetHumidity`, `targetLight`, chế độ `auto`/`manual`, `autoControl`, `autoOnTime`, `autoOffTime` → `RoomConfig` cập nhật → DynamoDB Streams kích hoạt Lambda đẩy lệnh MQTT QoS 1 xuống thiết bị.

### UJ-05: Tự động hóa bật/tắt theo lịch trình
- **Mục tiêu:** Giảm tiêu thụ năng lượng bằng cách tự động bật/tắt thiết bị theo khung giờ do Manager thiết lập (giờ Việt Nam `UTC+7`).
- **Luồng chính:** Manager bật `autoControl = ON` và cấu hình `autoOnTime` / `autoOffTime` (`HH:MM`). DynamoDB Streams kích hoạt `AutomationSetup` chuyển đổi sang `cron(M H * * ? *)` (UTC) và tạo/cập nhật rule EventBridge `Room_{roomId}_Auto_ON` / `Room_{roomId}_Auto_OFF`. Đến giờ, EventBridge gọi `AutomationHandler` publish `SET_STATE` (`ON`/`OFF`, `triggeredBy: "Schedule"`) qua MQTT.

### UJ-06: Phát hiện bất thường & Cảnh báo chủ động
- **Mục tiêu:** Báo động kịp thời khi chỉ số cảm biến vượt ngưỡng an toàn (ví dụ nhiệt độ cao bất thường hoặc độ ẩm vượt giới hạn).
- **Luồng chính:** `HandleTelemetry` kiểm tra ngưỡng cấu hình khi nhận dữ liệu từ IoT Core → phát sự kiện EventBridge (`source: "com.smartoffice.iot"`, `detail-type: "sensor.anomaly"`) → rule định tuyến sang Amazon SNS Topic gửi email cảnh báo kèm cơ chế cooldown chống spam thông báo lặp.

---

## 4. Phạm vi sản phẩm theo 2 mốc

### Mốc 1 — Baseline Parity (Tương đương bản hoàn thiện GitLab + FCJ Workshop)
- Đồng bộ đầy đủ **22 Lambda** theo cấu trúc 4 thư mục từ GitLab (`auth/`, `crud/`, `iot/`, `read-only/`) và bổ sung **2 Lambda tự động hóa** (`automation/AutomationSetup.py`, `automation/AutomationHandler.py`) theo workshop.
- Hoàn thiện giao diện **React 19 + Vite 6 + Tailwind v4 + Recharts** (bổ sung `jszip` & `file-saver` bị thiếu trên `origin/main` để tải bộ chứng chỉ IoT).
- Bổ sung **kịch bản giả lập thiết bị IoT** (`simulator/iot_device_simulator.py`) hỗ trợ mTLS X.509, Device Shadow và LWT.
- Sửa các điểm gãy CI hiện có (thiếu `lambda/.gitlab-ci.yml` trên `origin/main`, lỗi typo tên biến CloudFront trong `src/.gitlab-ci.yml`).
- Đưa **IaC** đầy đủ cho toàn bộ hạ tầng AWS (S3/CloudFront, Cognito, DynamoDB, Lambda, API Gateway, IoT Core, EventBridge, SNS, AWS Budgets).

### Mốc 2 — Cloud Production Hardening (Chuẩn CV Full-Stack + Cloud)
- **IaC thống nhất:** Khuyến nghị chuẩn hóa bằng **Terraform** (hoặc AWS SAM/CloudFormation gộp quản lý tập trung) cho mọi môi trường `Dev`/`Prod`, xóa bỏ thao tác tạo tay trên Console.
- **Bảo mật & Multi-Tenant Hardening:**
  - Kiểm tra RBAC (`Admin` vs `Manager` Cognito Groups) và đối chiếu `orgAlias` từ JWT claims ở tầng backend (không tin dữ liệu client tự gửi).
  - CORS allowlist qua biến môi trường thay cho `*`.
  - Siết Password Policy Cognito (`>= 8` ký tự, chữ hoa, chữ thường, số, ký tự đặc biệt).
  - IAM Least Privilege, xóa bỏ `Resource: "*"` ở các policy có thể giới hạn ARN.
  - Chuẩn hóa **một format MQTT topic duy nhất** trên toàn hệ thống.
- **Hiệu năng & Độ tin cậy:**
  - Bổ sung **GSI `officeId-roomId-index`** trên `RoomConfigTable` để loại bỏ thao tác DynamoDB `Scan`.
  - Bổ sung **SQS Dead-Letter Queue (DLQ)** và retry policy cho các luồng bất đồng bộ (IoT Rule, DynamoDB Streams, EventBridge).
- **Chất lượng & Tự động hóa CI/CD (Zero-AWS-Account Local Testing):**
  - Bộ unit/integration test Python (`pytest` + `moto` `mock_aws`) chạy nhanh trong bộ nhớ cho toàn bộ nhóm Lambda trên CI.
  - Môi trường tích hợp & demo local tùy chọn **không cần tài khoản AWS**: kết hợp **`aws/aws-emulator`** chính chủ AWS (CC0 1.0, Docker) để kiểm thử lời gọi SDK `boto3`/CLI thật và **`Eclipse Mosquitto`** (Docker) để giả lập MQTT broker cho luồng IoT.
  - Kiểm tra frontend (`eslint`, `vite build`, smoke test).
  - **GitHub Actions CI/CD** dùng **AWS OIDC** (không dùng static access keys) + quét secret bằng `gitleaks`.
- **Observability & Tài liệu CV:** Structured JSON logs, CloudWatch Alarms (Lambda Errors, API Gateway 5XX), AWS Budgets alert ($5), `README.md` chuẩn nhà tuyển dụng kèm sơ đồ kiến trúc và ảnh chụp màn hình.

### Ngoài phạm vi (Out of Scope)
- Sản xuất phần cứng ESP32 vật lý (dùng Python simulator trong phạm vi dự án).
- Ứng dụng mobile native (chỉ tập trung Web Responsive Console).
- Thu phí / billing SaaS và SSO doanh nghiệp (SAML/OIDC bên ngoài).
- Tự động triển khai hoặc giữ môi trường production trả phí chạy liên tục khi chưa có phê duyệt chi phí.

---

## 5. KPI & Tiêu chí thành công (Success Metrics)

| Nhóm | Chỉ số mục tiêu | Cách đo / Bằng chứng |
| :--- | :--- | :--- |
| **Chi phí Cloud (Dev)** | **≤ $2.00 / tháng** (ước tính đề xuất **$1.81/tháng**, **$21.72/năm** trên AWS Free Tier) | AWS Pricing Calculator + AWS Budgets cảnh báo ngưỡng 80% / 100% của **$5.00** |
| **Khả năng tái lập (IaC)** | **100%** tài nguyên AWS được định nghĩa bằng code (0 bước click tay Console) | `terraform validate` / `plan` hoặc CloudFormation lint pass trong CI |
| **Bảo mật (Security)** | **0** secret/khóa riêng/file `.env` trong Git; **0** lỗi wildcard quyền không giải trình | `gitleaks` pass trong CI + rà soát IAM policy & CORS |
| **Chất lượng mã (Testing)** | **100%** hàm Lambda có unit test đường đi chính & đường lỗi; FE build + lint xanh | `pytest` + `moto` pass; `npm run lint && npm run build` pass |
| **Phát triển/test local không cần AWS account** | **100%** unit tests và luồng integration/demo local chạy không cần credentials AWS thật | `pytest + moto` pass; Docker local `aws/aws-emulator` + `Eclipse Mosquitto` khởi động & smoke test pass |
| **Tính đầy đủ chức năng** | Đáp ứng đầy đủ **19 REST API endpoints**, **luồng IoT 2 chiều**, **EventBridge Schedule**, **SNS Alert** | Test tích hợp & demo end-to-end với simulator |
| **Định dạng dữ liệu thời gian** | Lưu timestamp dạng Unix epoch UTC; hiển thị/lập lịch người dùng theo **`Asia/Ho_Chi_Minh` (UTC+7)** | Unit test quy đổi múi giờ trong `AutomationSetup` & hiển thị UI |
