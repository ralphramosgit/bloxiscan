#!/usr/bin/env bash
# Deploy (or update) the bloxiscan-backend stack. Used by GitHub Actions and by hand:
#
#   AWS_PROFILE=bloxiscan infra/deploy.sh                      # keep the current worker image
#   AWS_PROFILE=bloxiscan infra/deploy.sh public.ecr.aws/...:sha
#
# Finds the default VPC and the subnets whose zone offers every GPU type, packages
# the Lambda code into the bootstrap stack's artifacts bucket, then deploys.
set -euo pipefail
cd "$(dirname "$0")/.."

STACK=bloxiscan-backend
export AWS_REGION=${AWS_REGION:-us-west-2}
IMAGE=${1:-}
TYPES=${GPU_INSTANCE_TYPES:-g4dn.xlarge,g5.xlarge}
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
NTYPES=$(tr ',' '\n' <<<"$TYPES" | wc -l | tr -d ' ')
ZONES=$(aws ec2 describe-instance-type-offerings --location-type availability-zone \
  --filters Name=instance-type,Values="$TYPES" --query 'InstanceTypeOfferings[].Location' --output text \
  | tr '\t' '\n' | sort | uniq -c | awk -v n="$NTYPES" '$1 == n {print $2}' | paste -sd, -)
SUBNETS=$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$VPC" Name=availability-zone,Values="$ZONES" \
  Name=map-public-ip-on-launch,Values=true --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
echo "VPC $VPC, zones $ZONES, subnets $SUBNETS"

PARAMS=(VpcId="$VPC" SubnetIds="$SUBNETS" GpuInstanceTypes="$TYPES")
if [[ -n "$IMAGE" ]]; then
  PARAMS+=(ImageUri="$IMAGE")
elif ! aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1; then
  REPO=$(aws ecr-public describe-repositories --region us-east-1 --repository-names bloxiscan-worker \
    --query 'repositories[0].repositoryUri' --output text)
  PARAMS+=(ImageUri="$REPO:latest")
fi

OUT=$(mktemp -d)
aws cloudformation package --template-file infra/backend.yaml \
  --s3-bucket "bloxiscan-artifacts-$ACCOUNT" --s3-prefix lambda \
  --output-template-file "$OUT/backend.packaged.yaml" >/dev/null
aws cloudformation deploy --stack-name "$STACK" --template-file "$OUT/backend.packaged.yaml" \
  --capabilities CAPABILITY_NAMED_IAM --tags app=bloxiscan --no-fail-on-empty-changeset \
  --parameter-overrides "${PARAMS[@]}"

aws cloudformation describe-stacks --stack-name "$STACK" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text
