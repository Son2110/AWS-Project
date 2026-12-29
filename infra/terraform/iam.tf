data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

locals {
  role_domains = toset([
    "auth_public",
    "admin_crud",
    "read_only",
    "iot_control",
    "automation",
  ])
}

resource "aws_iam_role" "lambda_domain" {
  for_each           = local.role_domains
  name               = "${var.project_name}-${var.environment}-role-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "lambda_basic" {
  for_each   = local.role_domains
  role       = aws_iam_role.lambda_domain[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# 1. Public & Auth Lambdas: Cognito user flows + Office/Manager lookup & reservation only.
data "aws_iam_policy_document" "auth_public" {
  statement {
    sid = "AuthTables"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.office.arn,
      aws_dynamodb_table.manager.arn,
    ]
  }

  statement {
    sid = "CognitoAuthFlows"
    actions = [
      "cognito-idp:SignUp",
      "cognito-idp:ConfirmSignUp",
      "cognito-idp:ResendConfirmationCode",
      "cognito-idp:InitiateAuth",
      "cognito-idp:GetUser",
      "cognito-idp:GlobalSignOut",
      "cognito-idp:ForgotPassword",
      "cognito-idp:ConfirmForgotPassword",
      "cognito-idp:RespondToAuthChallenge",
      "cognito-idp:AdminGetUser",
      "cognito-idp:AdminUpdateUserAttributes",
      "cognito-idp:AdminAddUserToGroup",
      "cognito-idp:CreateGroup",
    ]
    resources = [aws_cognito_user_pool.main.arn]
  }
}

resource "aws_iam_role_policy" "auth_public" {
  name   = "${var.project_name}-${var.environment}-auth-public"
  role   = aws_iam_role.lambda_domain["auth_public"].id
  policy = data.aws_iam_policy_document.auth_public.json
}

# 2. Admin CRUD Lambdas: Office/Manager CRUD + Cognito admin + room/IoT/schedule cleanup on DELETE_OFFICE.
data "aws_iam_policy_document" "admin_crud" {
  statement {
    sid = "AdminTables"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.office.arn,
      aws_dynamodb_table.manager.arn,
      aws_dynamodb_table.room_config.arn,
      "${aws_dynamodb_table.room_config.arn}/index/*",
    ]
  }

  statement {
    sid = "CognitoAdminManagement"
    actions = [
      "cognito-idp:AdminGetUser",
      "cognito-idp:AdminCreateUser",
      "cognito-idp:AdminDeleteUser",
      "cognito-idp:AdminUpdateUserAttributes",
      "cognito-idp:AdminAddUserToGroup",
      "cognito-idp:AdminRemoveUserFromGroup",
      "cognito-idp:AdminListGroupsForUser",
      "cognito-idp:CreateGroup",
    ]
    resources = [aws_cognito_user_pool.main.arn]
  }

  statement {
    sid = "CascadeIoTCleanup"
    actions = [
      "iot:ListThingPrincipals",
      "iot:DetachThingPrincipal",
      "iot:ListAttachedPolicies",
      "iot:ListPrincipalPolicies",
      "iot:DetachPolicy",
      "iot:UpdateCertificate",
      "iot:DeleteCertificate",
      "iot:DeleteThing",
    ]
    resources = [
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:thing/*",
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:cert/*",
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:policy/${aws_iot_policy.device.name}",
    ]
  }

  statement {
    sid = "CascadeScheduleCleanup"
    actions = [
      "events:ListTargetsByRule",
      "events:RemoveTargets",
      "events:DeleteRule",
    ]
    resources = [
      "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:rule/Room_*_Auto_*",
    ]
  }
}

resource "aws_iam_role_policy" "admin_crud" {
  name   = "${var.project_name}-${var.environment}-admin-crud"
  role   = aws_iam_role.lambda_domain["admin_crud"].id
  policy = data.aws_iam_policy_document.admin_crud.json
}

# 3. Read-Only Lambdas: strictly read DynamoDB and IoT Thing Shadow (no mutations).
data "aws_iam_policy_document" "read_only" {
  statement {
    sid = "ReadOnlyDynamoDB"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.office.arn,
      aws_dynamodb_table.manager.arn,
      aws_dynamodb_table.room_config.arn,
      "${aws_dynamodb_table.room_config.arn}/index/*",
      aws_dynamodb_table.room_log.arn,
    ]
  }

  statement {
    sid     = "ReadThingShadow"
    actions = ["iot:GetThingShadow"]
    resources = [
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:thing/*",
    ]
  }
}

resource "aws_iam_role_policy" "read_only" {
  name   = "${var.project_name}-${var.environment}-read-only"
  role   = aws_iam_role.lambda_domain["read_only"].id
  policy = data.aws_iam_policy_document.read_only.json
}

# 4. IoT Provisioning, Telemetry & Stream Lambdas.
data "aws_iam_policy_document" "iot_control" {
  statement {
    sid = "IoTDynamoDB"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.office.arn,
      aws_dynamodb_table.room_config.arn,
      "${aws_dynamodb_table.room_config.arn}/index/*",
      aws_dynamodb_table.room_log.arn,
    ]
  }

  statement {
    sid = "IoTStreamRead"
    actions = [
      "dynamodb:DescribeStream",
      "dynamodb:GetRecords",
      "dynamodb:GetShardIterator",
    ]
    resources = [aws_dynamodb_table.room_config.stream_arn]
  }

  statement {
    sid = "WildcardRequiredActions"
    actions = [
      "dynamodb:ListStreams",
      "iot:CreateKeysAndCertificate",
    ]
    resources = ["*"]
  }

  statement {
    sid = "IoTProvisionAndPublish"
    actions = [
      "iot:CreateThing",
      "iot:DeleteThing",
      "iot:UpdateCertificate",
      "iot:DeleteCertificate",
      "iot:AttachPolicy",
      "iot:DetachPolicy",
      "iot:ListAttachedPolicies",
      "iot:ListPrincipalPolicies",
      "iot:AttachThingPrincipal",
      "iot:DetachThingPrincipal",
      "iot:ListThingPrincipals",
      "iot:Publish",
    ]
    resources = [
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:thing/*",
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:cert/*",
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:policy/${aws_iot_policy.device.name}",
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/smart-office/*",
    ]
  }

  statement {
    sid = "EventBridgeAnomalyAndCleanup"
    actions = [
      "events:PutEvents",
      "events:ListTargetsByRule",
      "events:RemoveTargets",
      "events:DeleteRule",
    ]
    resources = [
      "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:event-bus/default",
      "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:rule/Room_*_Auto_*",
    ]
  }

  statement {
    sid       = "SQSDeadLetterQueue"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.async_dlq.arn]
  }
}

resource "aws_iam_role_policy" "iot_control" {
  name   = "${var.project_name}-${var.environment}-iot-control"
  role   = aws_iam_role.lambda_domain["iot_control"].id
  policy = data.aws_iam_policy_document.iot_control.json
}

# 5. Automation Lambdas: Stream read, EventBridge rule scheduling, MQTT publish, DLQ.
data "aws_iam_policy_document" "automation" {
  statement {
    sid = "AutomationStreamRead"
    actions = [
      "dynamodb:DescribeStream",
      "dynamodb:GetRecords",
      "dynamodb:GetShardIterator",
    ]
    resources = [aws_dynamodb_table.room_config.stream_arn]
  }

  statement {
    sid       = "ListStreams"
    actions   = ["dynamodb:ListStreams"]
    resources = ["*"]
  }

  statement {
    sid = "ManageScheduleRules"
    actions = [
      "events:PutRule",
      "events:DeleteRule",
      "events:PutTargets",
      "events:RemoveTargets",
      "events:ListTargetsByRule",
    ]
    resources = [
      "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:rule/Room_*_Auto_*",
    ]
  }

  statement {
    sid     = "PublishScheduleCommand"
    actions = ["iot:Publish"]
    resources = [
      "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/smart-office/*",
    ]
  }

  statement {
    sid       = "SQSDeadLetterQueue"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.async_dlq.arn]
  }
}

resource "aws_iam_role_policy" "automation" {
  name   = "${var.project_name}-${var.environment}-automation"
  role   = aws_iam_role.lambda_domain["automation"].id
  policy = data.aws_iam_policy_document.automation.json
}
