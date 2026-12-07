# How I would run this platform in production. This stack is only ever
# validated and planned, never applied: it would cost roughly 400 USD/month
# (see docs/production-design.md). The single-node k3s stack in
# infra/terraform is what actually runs.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.59"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "uptime-platform"
      Environment = "production"
      ManagedBy   = "terraform"
    }
  }
}

variable "region" {
  type    = string
  default = "eu-central-1"
}

variable "kubernetes_version" {
  type    = string
  default = "1.35"
}

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name = "uptime-prod"
  azs  = slice(data.aws_availability_zones.available.names, 0, 3)
}

# --- Network: three AZs, workloads in private subnets ----------------------
module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.9"

  name = local.name
  cidr = "10.30.0.0/16"
  azs  = local.azs

  public_subnets   = ["10.30.0.0/24", "10.30.1.0/24", "10.30.2.0/24"]       # ALB only
  private_subnets  = ["10.30.16.0/20", "10.30.32.0/20", "10.30.48.0/20"]    # EKS nodes
  database_subnets = ["10.30.100.0/24", "10.30.101.0/24", "10.30.102.0/24"] # RDS, no internet route

  enable_nat_gateway           = true
  one_nat_gateway_per_az       = true # an AZ outage must not cut the other AZs' egress
  create_database_subnet_group = true

  public_subnet_tags  = { "kubernetes.io/role/elb" = 1 }
  private_subnet_tags = { "kubernetes.io/role/internal-elb" = 1 }
}

# --- Kubernetes: managed control plane + managed node group -----------------
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.30"

  name               = local.name
  kubernetes_version = var.kubernetes_version
  vpc_id             = module.vpc.vpc_id
  subnet_ids         = module.vpc.private_subnets

  endpoint_public_access                   = true # restricted to office/VPN CIDRs in a real setup
  enable_cluster_creator_admin_permissions = true

  addons = {
    coredns                = {}
    kube-proxy             = {}
    vpc-cni                = { before_compute = true }
    eks-pod-identity-agent = { before_compute = true } # per-pod IAM roles instead of the node role
  }

  eks_managed_node_groups = {
    default = {
      instance_types = ["t3.medium"]
      min_size       = 2
      max_size       = 4
      desired_size   = 2 # one per AZ minimum, PodDisruptionBudgets keep the API up during upgrades
    }
  }
}

# --- Database: managed Postgres, Multi-AZ, automated backups ----------------
resource "aws_security_group" "rds" {
  name        = "${local.name}-rds"
  description = "Postgres reachable only from EKS nodes"
  vpc_id      = module.vpc.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "rds_from_nodes" {
  security_group_id            = aws_security_group.rds.id
  referenced_security_group_id = module.eks.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

module "db" {
  source  = "terraform-aws-modules/rds/aws"
  version = "~> 7.2"

  identifier           = local.name
  engine               = "postgres"
  engine_version       = "17"
  family               = "postgres17"
  major_engine_version = "17"
  instance_class       = "db.t4g.medium"

  allocated_storage     = 20
  max_allocated_storage = 100 # storage autoscaling instead of a "disk full" incident
  storage_encrypted     = true

  db_name  = "uptime"
  username = "uptime"
  port     = 5432
  # The master password lives in Secrets Manager and is rotated by RDS;
  # it never appears in Terraform state or in Git.
  manage_master_user_password = true

  multi_az                = true
  db_subnet_group_name    = module.vpc.database_subnet_group_name
  vpc_security_group_ids  = [aws_security_group.rds.id]
  backup_retention_period = 7 # point-in-time recovery, replaces the pg_dump CronJob
  deletion_protection     = true
  skip_final_snapshot     = false
}

output "cluster_name" {
  value = module.eks.cluster_name
}

output "db_endpoint" {
  value = module.db.db_instance_endpoint
}
