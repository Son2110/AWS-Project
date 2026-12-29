locals {
  lambda_source_dir = "${path.module}/../../lambda"

  lambda_functions = {
    # Auth (8)
    Signup                  = { handler = "auth/Signup.lambda_handler", role = "auth_public" }
    VerifySignup            = { handler = "auth/VerifySignup.lambda_handler", role = "auth_public" }
    ResendCode              = { handler = "auth/ResendCode.lambda_handler", role = "auth_public" }
    Login                   = { handler = "auth/Login.lambda_handler", role = "auth_public" }
    Logout                  = { handler = "auth/Logout.lambda_handler", role = "auth_public" }
    ForgotPassword          = { handler = "auth/ForgotPassword.lambda_handler", role = "auth_public" }
    ConfirmPassword         = { handler = "auth/ConfirmPassword.lambda_handler", role = "auth_public" }
    ChangeTemporaryPassword = { handler = "auth/ChangeTemporaryPassword.lambda_handler", role = "auth_public" }
    # CRUD (4)
    CreateOfficeAndManager = { handler = "crud/CreateOfficeAndManager.lambda_handler", role = "admin_crud" }
    UpdateOfficeAndManager = { handler = "crud/UpdateOfficeAndManager.lambda_handler", role = "admin_crud" }
    DeleteOfficeAndManager = { handler = "crud/DeleteOfficeAndManager.lambda_handler", role = "admin_crud" }
    UpdateProfile          = { handler = "crud/UpdateProfile.lambda_handler", role = "admin_crud" }
    # Read-only (5)
    ListOfficeAndManager = { handler = "read-only/ListOfficeAndManager.lambda_handler", role = "read_only" }
    GetOfficeDetail      = { handler = "read-only/GetOfficeDetail.lambda_handler", role = "read_only" }
    ListRoom             = { handler = "read-only/ListRoom.lambda_handler", role = "read_only" }
    GetRoomConfig        = { handler = "read-only/GetRoomConfig.lambda_handler", role = "read_only" }
    GetData              = { handler = "read-only/GetData.lambda_handler", role = "read_only" }
    # IoT (5)
    CreateRoomConfig = { handler = "iot/CreateRoomConfig.lambda_handler", role = "iot_control" }
    DeleteRoomConfig = { handler = "iot/DeleteRoomConfig.lambda_handler", role = "iot_control" }
    UpdateRoomConfig = { handler = "iot/UpdateRoomConfig.lambda_handler", role = "iot_control" }
    HandleTelemetry  = { handler = "iot/HandleTelemetry.lambda_handler", role = "iot_control" }
    StreamRoomConfig = { handler = "iot/StreamRoomConfig.lambda_handler", role = "iot_control" }
    # Automation (2)
    AutomationSetup   = { handler = "automation/AutomationSetup.lambda_handler", role = "automation" }
    AutomationHandler = { handler = "automation/AutomationHandler.lambda_handler", role = "automation" }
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
  role             = aws_iam_role.lambda_domain[each.value.role].arn
  runtime          = var.lambda_runtime
  handler          = each.value.handler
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

  dynamic "dead_letter_config" {
    for_each = contains(["iot_control", "automation"], each.value.role) ? [1] : []
    content {
      target_arn = aws_sqs_queue.async_dlq.arn
    }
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
