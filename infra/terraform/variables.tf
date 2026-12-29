variable "project_name" {
  description = "Project prefix for AWS resource names."
  type        = string
  default     = "smart-office"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)."
  type        = string
  default     = "dev"
}

variable "aws_region" {
  description = "AWS region for deployment."
  type        = string
  default     = "ap-southeast-1"
}

variable "allowed_origins" {
  description = "Comma-separated CORS origin allowlist for API responses."
  type        = string
  default     = "http://localhost:5173"
}

variable "alert_email" {
  description = "Email subscribed to SNS anomaly alerts and AWS Budget notifications."
  type        = string
  default     = "alerts@example.com"
}

variable "monthly_budget_limit_usd" {
  description = "Monthly AWS Budgets threshold in USD."
  type        = string
  default     = "5"
}

variable "anomaly_temp_max" {
  description = "Default maximum room temperature threshold (Celsius) before emitting anomaly event."
  type        = number
  default     = 35
}

variable "anomaly_humidity_max" {
  description = "Default maximum room humidity threshold (%) before emitting anomaly event."
  type        = number
  default     = 85
}

variable "anomaly_cooldown_seconds" {
  description = "Minimum seconds between repeated anomaly alerts for the same room."
  type        = number
  default     = 900
}

variable "lambda_runtime" {
  description = "Python runtime for Lambda functions."
  type        = string
  default     = "python3.12"
}
