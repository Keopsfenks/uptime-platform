output "public_ip" {
  value = aws_eip.k3s.public_ip
}

output "app_url" {
  description = "sslip.io turns the IP into a DNS name, which Let's Encrypt needs."
  value       = "https://${replace(aws_eip.k3s.public_ip, ".", "-")}.sslip.io"
}

output "instance_id" {
  value = aws_instance.k3s.id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "backup_bucket" {
  value = aws_s3_bucket.backups.bucket
}

output "github_deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN variable of the GitHub 'production' environment."
  value       = aws_iam_role.github_deploy.arn
}

output "ssm_session_command" {
  value = "aws ssm start-session --target ${aws_instance.k3s.id} --region ${var.region}"
}
