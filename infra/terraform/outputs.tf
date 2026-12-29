output "api_base_url" {
  description = "API Gateway invoke URL for the React frontend (VITE_API_BASE_URL)."
  value       = aws_api_gateway_stage.env.invoke_url
}

output "cloudfront_domain" {
  description = "CloudFront distribution domain serving the React SPA."
  value       = aws_cloudfront_distribution.frontend.domain_name
}

output "frontend_bucket_name" {
  description = "S3 bucket name for static SPA assets."
  value       = aws_s3_bucket.frontend.id
}

output "cognito_user_pool_id" {
  description = "Cognito User Pool ID."
  value       = aws_cognito_user_pool.main.id
}

output "cognito_client_id" {
  description = "Cognito Web App Client ID."
  value       = aws_cognito_user_pool_client.web.id
}

output "iot_endpoint" {
  description = "AWS IoT Core ATS data endpoint."
  value       = data.aws_iot_endpoint.data.endpoint_address
}

output "anomaly_topic_arn" {
  description = "SNS Topic ARN for sensor anomaly and ops alerts."
  value       = aws_sns_topic.anomaly_alerts.arn
}

output "async_dlq_url" {
  description = "SQS Dead-Letter Queue URL for failed async events."
  value       = aws_sqs_queue.async_dlq.url
}
