#!/usr/bin/env bash
# NOTE: accounts in an AWS Organization whose service control policy denies iam:CreateGroup/CreateUser
# (for example the console "projects" accounts) cannot use this; invite members with "Manage team" instead.
# Creates one IAM user per team member (group semcache-team). Asks for a temporary password (hidden).
read -rsp "Temporary password for the team users (12+ characters, changed at first sign-in): " PW; echo
aws cloudformation deploy --stack-name semcache-team --template-file aws/team-iam.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides InitialPassword="$PW" --no-fail-on-empty-changeset
unset PW
aws cloudformation describe-stacks --stack-name semcache-team --query "Stacks[0].Outputs" --output table
echo "Users: seif.sadouma, omar.elmoatez, ahmed.yasser"
