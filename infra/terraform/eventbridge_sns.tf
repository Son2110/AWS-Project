resource "aws_sqs_queue" "async_dlq" {
  name                      = "${var.project_name}-${var.environment}-async-dlq"
  message_retention_seconds = 1209600 # 14 days
  sqs_managed_sse_enabled   = true
}

data "aws_iam_policy_document" "dlq_policy" {
  statement {
    sid     = "AllowEventBridgeDLQ"
    actions = ["sqs:SendMessage"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
    resources = [aws_sqs_queue.async_dlq.arn]
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.sensor_anomaly.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "async_dlq" {
  queue_url = aws_sqs_queue.async_dlq.id
  policy    = data.aws_iam_policy_document.dlq_policy.json
}

resource "aws_sns_topic" "anomaly_alerts" {
  name = "${var.project_name}-${var.environment}-anomaly-alerts"
}

resource "aws_sns_topic_subscription" "anomaly_email" {
  topic_arn = aws_sns_topic.anomaly_alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

data "aws_iam_policy_document" "sns_publish_policy" {
  statement {
    sid     = "AllowEventBridgePublish"
    actions = ["SNS:Publish"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
    resources = [aws_sns_topic.anomaly_alerts.arn]
  }

  statement {
    sid     = "AllowCloudWatchAlarmsPublish"
    actions = ["SNS:Publish"]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    resources = [aws_sns_topic.anomaly_alerts.arn]
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "allow_eventbridge" {
  arn    = aws_sns_topic.anomaly_alerts.arn
  policy = data.aws_iam_policy_document.sns_publish_policy.json
}

resource "aws_cloudwatch_event_rule" "sensor_anomaly" {
  name        = "${var.project_name}-${var.environment}-sensor-anomaly"
  description = "Route Smart Office sensor anomalies to SNS email alerts"

  event_pattern = jsonencode({
    source      = ["com.smartoffice.iot"]
    detail-type = ["sensor.anomaly"]
  })
}

resource "aws_cloudwatch_event_target" "sensor_anomaly_sns" {
  rule      = aws_cloudwatch_event_rule.sensor_anomaly.name
  target_id = "AnomalyAlertsSNS"
  arn       = aws_sns_topic.anomaly_alerts.arn

  dead_letter_config {
    arn = aws_sqs_queue.async_dlq.arn
  }
}
