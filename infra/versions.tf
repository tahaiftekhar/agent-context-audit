terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # State is kept in a local file, which .gitignore excludes. It contains the
  # generated database password. Before a second person works on this, move
  # the state to an encrypted S3 backend.
}

provider "aws" {
  region = var.region

  # `offline_plan` lets `terraform plan` run without an AWS account, to review
  # what would be created. It must stay false for a real apply.
  skip_credentials_validation = var.offline_plan
  skip_requesting_account_id  = var.offline_plan
  skip_metadata_api_check     = var.offline_plan

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
    }
  }
}
