terraform {
  required_version = ">= 1.6.0"

  # Enable remote state before running deploy.yml against real AWS:
  # backend "s3" {
  #   bucket         = "<TF_STATE_BUCKET>"
  #   key            = "smart-office/terraform.tfstate"
  #   region         = "ap-southeast-1"
  #   dynamodb_table = "<TF_LOCK_TABLE>"
  #   encrypt        = true
  # }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_iot_endpoint" "data" {
  endpoint_type = "iot:Data-ATS"
}
