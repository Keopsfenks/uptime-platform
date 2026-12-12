variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "alert_email" {
  description = "Receives CloudWatch instance alarms."
  type        = string
}

variable "github_repository" {
  description = "owner/name of the GitHub repository allowed to deploy via OIDC."
  type        = string
  default     = "Keopsfenks/uptime-platform"
}

variable "github_oidc_subject_prefix" {
  description = <<-EOT
    Start of the OIDC "sub" claim GitHub sends for this repository. The repository
    uses immutable subjects, which carry the owner and repository IDs:
    repo:<owner>@<owner_id>/<repo>@<repo_id>. A repository deleted and recreated
    under the same name gets a new ID, so it cannot take over the deploy role.
    Read it with: gh api repos/OWNER/REPO/actions/oidc/customization/sub
  EOT
  type        = string
  default     = "repo:Keopsfenks@51726168/uptime-platform@1485100657"
}

variable "instance_type" {
  description = "2 GB RAM is the minimum for k3s + Postgres + Prometheus + Grafana."
  type        = string
  default     = "t3.small"
}

variable "k3s_version" {
  type    = string
  default = "v1.37.3+k3s1"
}

variable "ecr_credential_provider_version" {
  description = "Release of kubernetes/cloud-provider-aws that ships ecr-credential-provider."
  type        = string
  default     = "v1.37.0"
}

variable "ecr_credential_provider_sha256" {
  description = "Checksum of the linux/amd64 ecr-credential-provider binary for the version above."
  type        = string
  default     = "842e0fd8159f5ed8df2f38e6521e1e4f0a1ee80cf1e1ac119bbf20bf9c20681c"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "backup_retention_days" {
  type    = number
  default = 14
}
