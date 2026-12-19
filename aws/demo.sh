#!/usr/bin/env bash
# bash aws/demo.sh start  -> 2 web instances (one per Availability Zone) behind the load balancer
# bash aws/demo.sh stop   -> 0 instances (nothing left running)
STACK=${STACK:-semcache}; ASG=semcache-web-asg
URL=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='DemoUrl'].OutputValue" --output text)
TG=$(aws elbv2 describe-target-groups --names semcache-web-tg --query 'TargetGroups[0].TargetGroupArn' --output text)
if [ "${1:-start}" = "start" ]; then
  aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --min-size 2 --max-size 4 --desired-capacity 2
  echo "Starting 2 web instances (about 6-8 minutes: install + load the model)."
  for i in $(seq 1 40); do
    H=$(aws elbv2 describe-target-health --target-group-arn "$TG" --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text)
    echo "  healthy targets: $H/2"; [ "$H" -ge 1 ] && break; sleep 30
  done
  echo "Demo: $URL"
else
  aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --min-size 0 --desired-capacity 0
  echo "Web tier scaled to 0 instances."
fi
