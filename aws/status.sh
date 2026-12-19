#!/usr/bin/env bash
# Shows where the run is: worker state, the last log lines in CloudWatch, the results in S3.
STACK=${STACK:-semcache}
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
W=$(out WorkerInstanceId); B=$(out BucketName)
echo "Stack: $(aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text)"
echo "Worker $W: $(aws ec2 describe-instances --instance-ids "$W" --query 'Reservations[0].Instances[0].[State.Name,InstanceType,Placement.AvailabilityZone]' --output text)"
echo "--- last worker log lines (CloudWatch Logs /semcache/worker)"
aws logs tail /semcache/worker --since 2h 2>/dev/null | tail -n 15
echo "--- s3://$B/results/latest/"
aws s3 ls "s3://$B/results/latest/" 2>/dev/null || echo "(nothing yet - the run is still going)"
