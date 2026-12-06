data "aws_ssm_parameter" "ubuntu_ami" {
  # Canonical publishes the current Ubuntu 24.04 AMI id here, so no AMI id is hard-coded.
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "k3s" {
  ami                    = data.aws_ssm_parameter.ubuntu_ami.insecure_value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.k3s.id]
  iam_instance_profile   = aws_iam_instance_profile.k3s_node.name

  # t3 instances default to "unlimited" CPU credits, which can be billed.
  # "standard" throttles instead of charging - the right trade-off here.
  credit_specification {
    cpu_credits = "standard"
  }

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required" # IMDSv2 only (blocks SSRF-style credential theft)
    # 2 hops so containers can reach IMDS through the pod network. Trade-off:
    # every pod can use the node role. On EKS I would use Pod Identity / IRSA.
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  user_data = templatefile("${path.module}/user-data.sh.tftpl", {
    k3s_version                     = var.k3s_version
    ecr_credential_provider_version = var.ecr_credential_provider_version
    ecr_credential_provider_sha256  = var.ecr_credential_provider_sha256
    repository_url                  = "https://github.com/${var.github_repository}.git"
  })

  lifecycle {
    # The Postgres volume lives on this instance's disk. A new AMI or an edited
    # user-data script must not silently replace the machine (and the data).
    ignore_changes = [ami, user_data]
  }

  tags = { Name = "uptime-platform-k3s" }
}

resource "aws_eip" "k3s" {
  instance = aws_instance.k3s.id
  domain   = "vpc"
  tags     = { Name = "uptime-platform" }
}
