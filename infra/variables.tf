variable "region" {
  description = "AWS region for everything except CloudFront, which is global."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefix for resource names."
  type        = string
  default     = "agent-context-audit"
}

variable "availability_zones" {
  description = "Two zones. CloudFront VPC origins do not support zone id use1-az3; check which letter that is in your account with `aws ec2 describe-availability-zones`."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]

  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Give exactly two availability zones."
  }
}

variable "image_tag" {
  description = "Tag of the API image in ECR that the services run. Push the image before the first apply creates the services."
  type        = string
  default     = "latest"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_deletion_protection" {
  description = "Keep true. Set false only to tear the stack down."
  type        = bool
  default     = true
}

variable "github_token_parameter_arn" {
  description = "Optional. ARN of an SSM SecureString parameter holding a GitHub token (no scopes needed). Create it by hand so the token never enters Terraform state. Without it the app makes unauthenticated GitHub requests (60 per hour)."
  type        = string
  default     = null
}

variable "anthropic_model" {
  type    = string
  default = "claude-opus-5-5"
}

variable "openai_model" {
  type    = string
  default = "gpt-6.3-astra"
}

variable "log_retention_days" {
  type    = number
  default = 14
}

variable "cloudfront_prefix_list_id" {
  description = "Id of the AWS-managed prefix list com.amazonaws.global.cloudfront.origin-facing. Leave null and Terraform looks it up."
  type        = string
  default     = null
}

variable "offline_plan" {
  description = "Set true only to run `terraform plan` without AWS credentials. See infra/CLAUDE.md."
  type        = bool
  default     = false
}
