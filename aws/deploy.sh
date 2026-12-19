#!/usr/bin/env bash
# Run in AWS CloudShell (region us-east-1):
#   git clone https://github.com/SeifSadoma1/semantic-cache-azure && cd semantic-cache-azure && bash aws/deploy.sh
set -euo pipefail
STACK=${STACK:-semcache}
REGION=${AWS_REGION:-${AWS_DEFAULT_REGION:-$(aws configure get region)}}
echo "Region: $REGION   Account: $(aws sts get-caller-identity --query Account --output text)"

# 1) Gemini API key -> SSM Parameter Store (SecureString). Typed here, never stored in the repo.
if ! aws ssm get-parameter --name /semcache/gemini-api-key >/dev/null 2>&1; then
  read -rsp "Paste your Gemini API key (input is hidden): " GKEY; echo
  aws ssm put-parameter --name /semcache/gemini-api-key --type SecureString --value "$GKEY" --overwrite >/dev/null
  unset GKEY
  echo "Saved the key in SSM Parameter Store as /semcache/gemini-api-key (SecureString)."
fi

# 2) Create or update the whole stack from the template (VPC, EC2, S3, ALB, ASG, Lambda, CloudWatch)
aws cloudformation deploy --stack-name "$STACK" --template-file aws/cloudformation.yaml --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset
aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs" --output table
echo
echo "The worker EC2 instance is now installing and running the experiments (about 45-60 minutes)."
echo "Follow it with:  bash aws/status.sh"
