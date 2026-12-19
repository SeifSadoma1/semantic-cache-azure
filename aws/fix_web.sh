#!/usr/bin/env bash
# Run in CloudShell: re-reads the Gemini key on every running web instance and restarts the app (via SSM Run Command).
IDS=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names semcache-web-asg --query 'AutoScalingGroups[0].Instances[].InstanceId' --output text)
echo "Web instances: $IDS"
aws ssm send-command --instance-ids $IDS --document-name AWS-RunShellScript --comment "semcache fix web key" \
  --parameters 'commands=["cd /home/ubuntu/app && sudo -u ubuntu git pull -q && KEY=$(bash aws/fetch_key.sh) && sed -i \"/^GEMINI_API_KEY=/d\" .env && printf \"GEMINI_API_KEY=%s\\n\" \"$KEY\" >> .env; unset KEY; systemctl restart semcache-web; echo restarted"]' \
  --query 'Command.CommandId' --output text
echo "Sent. The app restarts in ~1 minute; then: bash aws/demo.sh start (it only waits for healthy targets)."
