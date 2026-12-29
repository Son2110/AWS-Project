resource "aws_cloudwatch_metric_alarm" "dlq_not_empty" {
  alarm_name          = "${var.project_name}-${var.environment}-dlq-messages"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  alarm_description   = "Triggers when failed IoT/Stream/EventBridge messages land in the DLQ."
  alarm_actions       = [aws_sns_topic.anomaly_alerts.arn]

  dimensions = {
    QueueName = aws_sqs_queue.async_dlq.name
  }
}

resource "aws_cloudwatch_metric_alarm" "telemetry_errors" {
  alarm_name          = "${var.project_name}-${var.environment}-telemetry-errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  alarm_description   = "Triggers when HandleTelemetry records any execution errors."
  alarm_actions       = [aws_sns_topic.anomaly_alerts.arn]

  dimensions = {
    FunctionName = aws_lambda_function.handlers["HandleTelemetry"].function_name
  }
}

resource "aws_budgets_budget" "monthly_cost" {
  name         = "${var.project_name}-${var.environment}-monthly-budget"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_limit_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
