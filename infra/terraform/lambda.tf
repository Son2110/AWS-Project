locals {
  lambda_source_dir = "${path.module}/../../lambda"

  lambda_functions = {
    # Auth (8)
    Signup                  = "auth/Signup.lambda_handler"
    VerifySignup            = "auth/VerifySignup.lambda_handler"
    ResendCode              = "auth/ResendCode.lambda_handler"
    Login                   = "auth/Login.lambda_handler"
    Logout                  = "auth/Logout.lambda_handler"
    ForgotPassword          = "auth/ForgotPassword.lambda_handler"
    ConfirmPassword         = "auth/ConfirmPassword.lambda_handler"
    ChangeTemporaryPassword = "auth/ChangeTemporaryPassword.lambda_handler"
    # CRUD (4)
    CreateOfficeAndManager = "crud/CreateOfficeAndManager.lambda_handler"
    UpdateOfficeAndManager = "crud/UpdateOfficeAndManager.lambda_handler"
    DeleteOfficeAndManager = "crud/DeleteOfficeAndManager.lambda_handler"
    UpdateProfile          = "crud/UpdateProfile.lambda_handler"
    # Read-only (5)
    ListOfficeAndManager = "read-only/ListOfficeAndManager.lambda_handler"
    GetOfficeDetail      = "read-only/GetOfficeDetail.lambda_handler"
    ListRoom             = "read-only/ListRoom.lambda_handler"
    GetRoomConfig        = "read-only/GetRoomConfig.lambda_handler"
    GetData              = "read-only/GetData.lambda_handler"
    # IoT (5)
    CreateRoomConfig = "iot/CreateRoomConfig.lambda_handler"
    DeleteRoomConfig = "iot/DeleteRoomConfig.lambda_handler"
    UpdateRoomConfig = "iot/UpdateRoomConfig.lambda_handler"
    HandleTelemetry  = "iot/HandleTelemetry.lambda_handler"
    StreamRoomConfig = "iot/StreamRoomConfig.lambda_handler"
    # Automation (2)
    AutomationSetup   = "automation/AutomationSetup.lambda_handler"
    AutomationHandler = "automation/AutomationHandler.lambda_handler"
  }

  common_lambda_env = {
    ALLOWED_ORIGINS          = var.allowed_origins
    OFFICE_TABLE             = aws_dynamodb_table.office.name
    MANAGER_TABLE            = aws_dynamodb_table.manager.name
    ROOM_CONFIG_TABLE        = aws_dynamodb_table.room_config.name
    ROOM_LOG_TABLE           = aws_dynamodb_table.room_log.name
    SENSOR_LOG_TABLE         = aws_dynamodb_table.room_log.name
    USER_POOL_ID             = aws_cognito_user_pool.main.id
    USER_POOL_CLIENT_ID      = aws_cognito_user_pool_client.web.id
    AWS_IOT_ENDPOINT         = data.aws_iot_endpoint.data.endpoint_address
    IOT_DEVICE_POLICY_NAME   = aws_iot_policy.device.name
    ANOMALY_TEMP_MAX         = tostring(var.anomaly_temp_max)
    ANOMALY_HUMIDITY_MAX     = tostring(var.anomaly_humidity_max)
    ANOMALY_COOLDOWN_SECONDS = tostring(var.anomaly_cooldown_seconds)
    EVENT_BUS_NAME           = "default"
  }
}

data "archive_file" "lambda_bundle" {
  type        = "zip"
  source_dir  = local.lambda_source_dir
  output_path = "${path.module}/.build/lambda_bundle.zip"
  excludes    = ["__pycache__", "*.pyc", ".gitlab-ci.yml"]
}

resource "aws_lambda_function" "handlers" {
  for_each = local.lambda_functions

  function_name    = "${var.project_name}-${var.environment}-${each.key}"
  role             = aws_iam_role.lambda_exec.arn
  runtime          = var.lambda_runtime
  handler          = each.value
  filename         = data.archive_file.lambda_bundle.output_path
  source_code_hash = data.archive_file.lambda_bundle.output_base64sha256
  timeout          = 15
  memory_size      = 256

  environment {
    variables = merge(
      local.common_lambda_env,
      each.key == "AutomationSetup" ? {
        AUTOMATION_HANDLER_ARN = "arn:aws:lambda:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:function:${var.project_name}-${var.environment}-AutomationHandler"
      } : {}
    )
  }

  dead_letter_config {
    target_arn = aws_sqs_queue.async_dlq.arn
  }
}

resource "aws_lambda_event_source_mapping" "stream_room_config" {
  event_source_arn               = aws_dynamodb_table.room_config.stream_arn
  function_name                  = aws_lambda_function.handlers["StreamRoomConfig"].arn
  starting_position              = "LATEST"
  batch_size                     = 10
  maximum_retry_attempts         = 2
  bisect_batch_on_function_error = true

  destination_config {
    on_failure {
      destination_arn = aws_sqs_queue.async_dlq.arn
    }
  }
}

resource "aws_lambda_event_source_mapping" "automation_setup" {
  event_source_arn               = aws_dynamodb_table.room_config.stream_arn
  function_name                  = aws_lambda_function.handlers["AutomationSetup"].arn
  starting_position              = "LATEST"
  batch_size                     = 10
  maximum_retry_attempts         = 2
  bisect_batch_on_function_error = true

  destination_config {
    on_failure {
      destination_arn = aws_sqs_queue.async_dlq.arn
    }
  }
}

resource "aws_lambda_permission" "allow_eventbridge_automation" {
  statement_id  = "AllowExecutionFromEventBridgeSchedules"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.handlers["AutomationHandler"].function_name
  principal     = "events.amazonaws.com"
  source_arn    = "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:rule/Room_*_Auto_*"
}
