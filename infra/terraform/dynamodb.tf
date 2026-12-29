resource "aws_dynamodb_table" "office" {
  name         = "${var.project_name}-${var.environment}-office"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "orgAlias"
  range_key    = "entityId"

  attribute {
    name = "orgAlias"
    type = "S"
  }

  attribute {
    name = "entityId"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_dynamodb_table" "manager" {
  name         = "${var.project_name}-${var.environment}-manager"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "orgAlias"
  range_key    = "userId"

  attribute {
    name = "orgAlias"
    type = "S"
  }

  attribute {
    name = "userId"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_dynamodb_table" "room_config" {
  name             = "${var.project_name}-${var.environment}-room-config"
  billing_mode     = "PAY_PER_REQUEST"
  hash_key         = "roomId"
  range_key        = "officeId"
  stream_enabled   = true
  stream_view_type = "NEW_AND_OLD_IMAGES"

  attribute {
    name = "roomId"
    type = "S"
  }

  attribute {
    name = "officeId"
    type = "S"
  }

  global_secondary_index {
    name            = "officeId-roomId-index"
    hash_key        = "officeId"
    range_key       = "roomId"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_dynamodb_table" "room_log" {
  name         = "${var.project_name}-${var.environment}-room-log"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "roomId"
  range_key    = "timestamp"

  attribute {
    name = "roomId"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "N"
  }

  ttl {
    attribute_name = "expireAt"
    enabled        = true
  }

  server_side_encryption {
    enabled = true
  }
}
