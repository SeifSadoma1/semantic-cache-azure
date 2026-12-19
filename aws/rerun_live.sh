#!/usr/bin/env bash
# Run in CloudShell: starts the stopped worker and reruns only the live Gemini step + report.
STACK=${STACK:-semcache}
W=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='WorkerInstanceId'].OutputValue" --output text)
aws ec2 start-instances --instance-ids "$W" >/dev/null && echo "Starting worker $W ..."
aws ec2 wait instance-running --instance-ids "$W"
for i in $(seq 1 30); do
  S=$(aws ssm describe-instance-information --filters Key=InstanceIds,Values="$W" --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null)
  [ "$S" = "Online" ] && break; echo "  waiting for the SSM agent ($S)"; sleep 10
done
aws ssm send-command --instance-ids "$W" --document-name AWS-RunShellScript --comment "semcache rerun live" \
  --parameters 'commands=["cd /home/ubuntu/app && sudo -u ubuntu git pull -q && nohup bash aws/worker_rerun_live.sh >/dev/null 2>&1 &"]' \
  --query 'Command.CommandId' --output text
echo "Rerun started (about 15 minutes). Follow it with: bash aws/status.sh"
