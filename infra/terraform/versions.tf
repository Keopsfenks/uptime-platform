terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # The bucket name contains the account id, so it is passed at init time:
  #   terraform init -backend-config="bucket=<state_bucket output of infra/bootstrap>"
  # use_lockfile = S3-native state locking (no DynamoDB table needed since Terraform 1.10).
  backend "s3" {
    key          = "uptime-platform/terraform.tfstate"
    region       = "eu-central-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "uptime-platform"
      ManagedBy = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
