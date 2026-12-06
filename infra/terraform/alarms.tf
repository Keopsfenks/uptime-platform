resource "aws_sns_topic" "alerts" {
  name = "uptime-platform-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# The in-cluster Alertmanager cannot tell me that the machine itself is gone,
# so the node is watched from outside, by CloudWatch.
resource "aws_cloudwatch_metric_alarm" "system_status" {
  alarm_name          = "uptime-platform-system-status-check"
  alarm_description   = "AWS-side hardware/network problem. Recovery moves the instance to healthy hardware (same EBS, same IP)."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.k3s.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions = [
    "arn:aws:automate:${data.aws_region.current.region}:ec2:recover",
    aws_sns_topic.alerts.arn,
  ]
  ok_actions = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "instance_status" {
  alarm_name          = "uptime-platform-instance-status-check"
  alarm_description   = "Guest OS problem (kernel panic, out of memory, full disk). Rebooted automatically."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = aws_instance.k3s.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions = [
    "arn:aws:automate:${data.aws_region.current.region}:ec2:reboot",
    aws_sns_topic.alerts.arn,
  ]
  ok_actions = [aws_sns_topic.alerts.arn]
}
