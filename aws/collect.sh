#!/usr/bin/env bash
# Collects the evidence for the report into semcache_aws_evidence.zip (download it from CloudShell: Actions -> Download file).
STACK=${STACK:-semcache}
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
B=$(out BucketName); W=$(out WorkerInstanceId)
rm -rf evidence && mkdir -p evidence/results
aws s3 cp "s3://$B/results/latest/" evidence/results/ --recursive --quiet
[ -f load_test_results.json ] && cp load_test_results.json evidence/ && aws s3 cp load_test_results.json "s3://$B/results/loadtest/load_test_results.json" --quiet
aws s3 ls "s3://$B/" --recursive --human-readable > evidence/s3_layout.txt
aws s3api get-public-access-block --bucket "$B" > evidence/s3_public_access_block.json
aws s3api get-bucket-versioning --bucket "$B" > evidence/s3_versioning.json
aws ec2 describe-instances --filters Name=tag:Project,Values=semcache --query 'Reservations[].Instances[].{id:InstanceId,type:InstanceType,ami:ImageId,key:KeyName,az:Placement.AvailabilityZone,subnet:SubnetId,state:State.Name,profile:IamInstanceProfile.Arn,launched:LaunchTime}' > evidence/ec2_instances.json
aws ec2 describe-volumes --filters Name=attachment.instance-id,Values="$W" --query 'Volumes[].{size:Size,type:VolumeType,encrypted:Encrypted}' > evidence/ebs_worker.json
aws ec2 describe-security-groups --filters Name=tag:Name,Values=semcache-* --query 'SecurityGroups[].{name:GroupName,in:IpPermissions}' > evidence/security_groups.json
aws ec2 describe-subnets --filters Name=tag:Name,Values=semcache-* --query 'Subnets[].{name:Tags[?Key==`Name`]|[0].Value,cidr:CidrBlock,az:AvailabilityZone,public:MapPublicIpOnLaunch}' > evidence/subnets.json
aws autoscaling describe-scaling-activities --auto-scaling-group-name semcache-web-asg --max-items 30 > evidence/asg_activities.json
aws elbv2 describe-target-health --target-group-arn "$(aws elbv2 describe-target-groups --names semcache-web-tg --query 'TargetGroups[0].TargetGroupArn' --output text)" > evidence/target_health.json
aws cloudwatch describe-alarms --alarm-name-prefix semcache > evidence/alarms.json
aws cloudwatch describe-alarms --query "MetricAlarms[?contains(AlarmName,'semcache-web-asg')]" > evidence/scaling_alarms.json
aws logs tail /semcache/worker --since 12h > evidence/worker_log.txt 2>/dev/null
aws logs tail /aws/lambda/semcache-results-summary --since 12h > evidence/lambda_log.txt 2>/dev/null
aws cloudwatch get-metric-statistics --namespace AWS/AutoScaling --metric-name GroupInServiceInstances --dimensions Name=AutoScalingGroupName,Value=semcache-web-asg --start-time "$(date -u -d '-6 hours' +%FT%TZ)" --end-time "$(date -u +%FT%TZ)" --period 60 --statistics Maximum > evidence/asg_instances_metric.json
aws cloudwatch get-metric-statistics --namespace AWS/EC2 --metric-name CPUUtilization --dimensions Name=AutoScalingGroupName,Value=semcache-web-asg --start-time "$(date -u -d '-6 hours' +%FT%TZ)" --end-time "$(date -u +%FT%TZ)" --period 60 --statistics Average > evidence/asg_cpu_metric.json
aws cloudwatch get-metric-statistics --namespace AWS/EC2 --metric-name CPUUtilization --dimensions Name=InstanceId,Value="$W" --start-time "$(date -u -d '-12 hours' +%FT%TZ)" --end-time "$(date -u +%FT%TZ)" --period 300 --statistics Average > evidence/worker_cpu_metric.json
rm -f semcache_aws_evidence.zip && zip -qr semcache_aws_evidence.zip evidence && echo "Wrote $(pwd)/semcache_aws_evidence.zip"
