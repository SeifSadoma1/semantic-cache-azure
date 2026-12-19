#!/usr/bin/env bash
# Deletes every billable resource. The S3 bucket is kept (DeletionPolicy: Retain) so the results stay.
aws cloudformation delete-stack --stack-name "${STACK:-semcache}" && echo "Deleting stack ${STACK:-semcache} (takes ~5 minutes)."
