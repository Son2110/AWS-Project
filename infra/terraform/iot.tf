resource "aws_iot_policy" "device" {
  name = "SmartOffice-IoT-Core-${title(var.environment)}-DevicePolicy"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["iot:Connect"]
        Resource = "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:client/$${iot:Connection.Thing.ThingName}"
      },
      {
        Effect = "Allow"
        Action = ["iot:Publish"]
        Resource = [
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/smart-office/$${iot:Connection.Thing.Attributes[officeId]}/$${iot:Connection.Thing.Attributes[roomId]}/telemetry",
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/$aws/things/$${iot:Connection.Thing.ThingName}/shadow/update",
        ]
      },
      {
        Effect = "Allow"
        Action = ["iot:Subscribe"]
        Resource = [
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topicfilter/smart-office/$${iot:Connection.Thing.Attributes[officeId]}/$${iot:Connection.Thing.Attributes[roomId]}/config",
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topicfilter/$aws/things/$${iot:Connection.Thing.ThingName}/shadow/update/delta",
        ]
      },
      {
        Effect = "Allow"
        Action = ["iot:Receive"]
        Resource = [
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/smart-office/$${iot:Connection.Thing.Attributes[officeId]}/$${iot:Connection.Thing.Attributes[roomId]}/config",
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/$aws/things/$${iot:Connection.Thing.ThingName}/shadow/update/delta",
        ]
      }
    ]
  })
}

resource "aws_iot_topic_rule" "telemetry" {
  name        = "${replace(var.project_name, "-", "_")}_${var.environment}_telemetry"
  description = "Forward Smart Office telemetry messages to HandleTelemetry Lambda"
  enabled     = true
  sql         = "SELECT *, topic(2) AS officeId, topic(3) AS roomId FROM 'smart-office/+/+/telemetry'"
  sql_version = "2016-03-23"

  lambda {
    function_arn = aws_lambda_function.handlers["HandleTelemetry"].arn
  }

  error_action {
    sqs {
      queue_url  = aws_sqs_queue.async_dlq.url
      role_arn   = aws_iam_role.iot_rule_dlq.arn
      use_base64 = false
    }
  }
}

data "aws_iam_policy_document" "iot_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["iot.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "iot_rule_dlq" {
  name               = "${var.project_name}-${var.environment}-iot-dlq"
  assume_role_policy = data.aws_iam_policy_document.iot_assume.json
}

resource "aws_iam_role_policy" "iot_rule_dlq" {
  name = "send-to-dlq"
  role = aws_iam_role.iot_rule_dlq.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = aws_sqs_queue.async_dlq.arn
      }
    ]
  })
}

resource "aws_lambda_permission" "allow_iot_telemetry" {
  statement_id  = "AllowExecutionFromIoTRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.handlers["HandleTelemetry"].function_name
  principal     = "iot.amazonaws.com"
  source_arn    = aws_iot_topic_rule.telemetry.arn
}
