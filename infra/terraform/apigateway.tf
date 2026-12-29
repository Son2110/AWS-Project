resource "aws_api_gateway_rest_api" "api" {
  name        = "${var.project_name}-${var.environment}-api"
  description = "Smart Office Serverless REST API"
}

resource "aws_api_gateway_authorizer" "cognito" {
  name            = "${var.project_name}-${var.environment}-cognito-auth"
  rest_api_id     = aws_api_gateway_rest_api.api.id
  type            = "COGNITO_USER_POOLS"
  provider_arns   = [aws_cognito_user_pool.main.arn]
  identity_source = "method.request.header.Authorization"
}

locals {
  api_routes = {
    "auth/signup"                    = { method = "POST", lambda = "Signup", auth = false }
    "auth/verify"                    = { method = "POST", lambda = "VerifySignup", auth = false }
    "auth/resend-code"               = { method = "POST", lambda = "ResendCode", auth = false }
    "auth/login"                     = { method = "POST", lambda = "Login", auth = false }
    "auth/logout"                    = { method = "POST", lambda = "Logout", auth = true }
    "auth/forgot-password"           = { method = "POST", lambda = "ForgotPassword", auth = false }
    "auth/confirm-forgot-password"   = { method = "POST", lambda = "ConfirmPassword", auth = false }
    "auth/change-temporary-password" = { method = "POST", lambda = "ChangeTemporaryPassword", auth = false }

    "admin/office-with-manager"       = { method = "POST", lambda = "CreateOfficeAndManager", auth = true }
    "admin/list-office-and-manager"   = { method = "GET", lambda = "ListOfficeAndManager", auth = true }
    "admin/office-detail"             = { method = "GET", lambda = "GetOfficeDetail", auth = true }
    "admin/update-office-and-manager" = { method = "PUT", lambda = "UpdateOfficeAndManager", auth = true }
    "admin/delete-office-and-manager" = { method = "DELETE", lambda = "DeleteOfficeAndManager", auth = true }
    "admin/profile-update"            = { method = "POST", lambda = "UpdateProfile", auth = true }

    "manager/list-room"          = { method = "GET", lambda = "ListRoom", auth = true }
    "manager/create-room-config" = { method = "POST", lambda = "CreateRoomConfig", auth = true }
    "manager/delete-room-config" = { method = "DELETE", lambda = "DeleteRoomConfig", auth = true }
    "manager/config-room-get"    = { method = "GET", lambda = "GetRoomConfig", auth = true, path = "manager/config-room" }
    "manager/config-room-post"   = { method = "POST", lambda = "UpdateRoomConfig", auth = true, path = "manager/config-room" }
    "manager/sensor-data"        = { method = "GET", lambda = "GetData", auth = true }
  }

  parent_segments = toset(["auth", "admin", "manager"])

  unique_leaf_paths = toset([
    for k, v in local.api_routes : lookup(v, "path", k)
  ])
}

resource "aws_api_gateway_resource" "group" {
  for_each    = local.parent_segments
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_rest_api.api.root_resource_id
  path_part   = each.value
}

resource "aws_api_gateway_resource" "leaf" {
  for_each    = local.unique_leaf_paths
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_resource.group[split("/", each.value)[0]].id
  path_part   = split("/", each.value)[1]
}

resource "aws_api_gateway_method" "route" {
  for_each      = local.api_routes
  rest_api_id   = aws_api_gateway_rest_api.api.id
  resource_id   = aws_api_gateway_resource.leaf[lookup(each.value, "path", each.key)].id
  http_method   = each.value.method
  authorization = each.value.auth ? "COGNITO_USER_POOLS" : "NONE"
  authorizer_id = each.value.auth ? aws_api_gateway_authorizer.cognito.id : null
}

resource "aws_api_gateway_integration" "route" {
  for_each                = local.api_routes
  rest_api_id             = aws_api_gateway_rest_api.api.id
  resource_id             = aws_api_gateway_resource.leaf[lookup(each.value, "path", each.key)].id
  http_method             = aws_api_gateway_method.route[each.key].http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.handlers[each.value.lambda].invoke_arn
}

# CORS preflight (OPTIONS) MOCK integration on every API Gateway resource.
resource "aws_api_gateway_method" "cors_options" {
  for_each      = local.unique_leaf_paths
  rest_api_id   = aws_api_gateway_rest_api.api.id
  resource_id   = aws_api_gateway_resource.leaf[each.value].id
  http_method   = "OPTIONS"
  authorization = "NONE"
}

resource "aws_api_gateway_integration" "cors_options" {
  for_each    = local.unique_leaf_paths
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.leaf[each.value].id
  http_method = aws_api_gateway_method.cors_options[each.value].http_method
  type        = "MOCK"
  request_templates = {
    "application/json" = "{\"statusCode\": 200}"
  }
}

resource "aws_api_gateway_method_response" "cors_options" {
  for_each    = local.unique_leaf_paths
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.leaf[each.value].id
  http_method = aws_api_gateway_method.cors_options[each.value].http_method
  status_code = "200"
  response_parameters = {
    "method.response.header.Access-Control-Allow-Headers" = true
    "method.response.header.Access-Control-Allow-Methods" = true
    "method.response.header.Access-Control-Allow-Origin"  = true
  }
}

resource "aws_api_gateway_integration_response" "cors_options" {
  for_each    = local.unique_leaf_paths
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.leaf[each.value].id
  http_method = aws_api_gateway_method.cors_options[each.value].http_method
  status_code = aws_api_gateway_method_response.cors_options[each.value].status_code
  response_parameters = {
    "method.response.header.Access-Control-Allow-Headers" = "'Content-Type,Authorization'"
    "method.response.header.Access-Control-Allow-Methods" = "'GET,POST,PUT,DELETE,OPTIONS'"
    "method.response.header.Access-Control-Allow-Origin"  = "'${split(",", var.allowed_origins)[0]}'"
  }
  depends_on = [aws_api_gateway_integration.cors_options]
}

resource "aws_api_gateway_gateway_response" "cors_4xx" {
  rest_api_id   = aws_api_gateway_rest_api.api.id
  response_type = "DEFAULT_4XX"
  response_parameters = {
    "gatewayresponse.header.Access-Control-Allow-Origin"  = "'${split(",", var.allowed_origins)[0]}'"
    "gatewayresponse.header.Access-Control-Allow-Headers" = "'Content-Type,Authorization'"
  }
}

resource "aws_api_gateway_gateway_response" "cors_5xx" {
  rest_api_id   = aws_api_gateway_rest_api.api.id
  response_type = "DEFAULT_5XX"
  response_parameters = {
    "gatewayresponse.header.Access-Control-Allow-Origin"  = "'${split(",", var.allowed_origins)[0]}'"
    "gatewayresponse.header.Access-Control-Allow-Headers" = "'Content-Type,Authorization'"
  }
}

resource "aws_lambda_permission" "apigw" {
  for_each      = local.api_routes
  statement_id  = "AllowAPIGateway-${replace(each.key, "/", "-")}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.handlers[each.value.lambda].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.api.execution_arn}/*/${each.value.method}/${lookup(each.value, "path", each.key)}"
}

resource "aws_api_gateway_deployment" "api" {
  rest_api_id = aws_api_gateway_rest_api.api.id

  triggers = {
    redeployment = sha1(jsonencode([
      for k, v in local.api_routes : [k, v.method, v.lambda, v.auth]
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [
    aws_api_gateway_integration.route,
    aws_api_gateway_integration_response.cors_options,
  ]
}

resource "aws_api_gateway_stage" "env" {
  deployment_id = aws_api_gateway_deployment.api.id
  rest_api_id   = aws_api_gateway_rest_api.api.id
  stage_name    = var.environment
}
