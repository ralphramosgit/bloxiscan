#!/usr/bin/env bash
# Deploy (or update) the bloxiscan-backend stack. Used by GitHub Actions and by hand:
#
#   AWS_PROFILE=bloxiscan infra/deploy.sh                      # keep the current worker image
#   AWS_PROFILE=bloxiscan infra/deploy.sh public.ecr.aws/...:sha
#
# Picks the GPU machine by the account's quota (set SCAN_VCPUS=8 to stay on the smaller one),
# finds the default VPC and the subnets whose zone offers every GPU type, packages
# the Lambda code into the bootstrap stack's artifacts bucket, then deploys.
set -euo pipefail
cd "$(dirname "$0")/.."

STACK=bloxiscan-backend
export AWS_REGION=${AWS_REGION:-us-west-2}
IMAGE=${1:-}
# The biggest machine the account may start: a job that needs more than the quota would wait forever
QUOTA=$(aws service-quotas get-service-quota --service-code ec2 --quota-code L-DB2E81BA \
  --query 'Quota.Value' --output text 2>/dev/null || echo 8)
if [[ -z "${SCAN_VCPUS:-}" ]]; then
  if (( ${QUOTA%.*} >= 16 )); then SCAN_VCPUS=16; else SCAN_VCPUS=8; fi
fi
if [[ "$SCAN_VCPUS" == 16 ]]; then SIZE=4xlarge MEMORY=58000; else SIZE=2xlarge MEMORY=28000; fi
# full: every frame, the most accurate shape. fast: fewer frames, under a minute on 8 vCPUs
SCAN_QUALITY=${SCAN_QUALITY:-$([[ "$SCAN_VCPUS" == 16 ]] && echo full || echo fast)}
if [[ "$SCAN_QUALITY" == full ]]; then FRAMES=200 FEATURES=4096; else FRAMES=130 FEATURES=2048; fi
TYPES=${GPU_INSTANCE_TYPES:-g6.$SIZE,g5.$SIZE}
echo "GPU quota ${QUOTA%.*} vCPUs: scanning on $TYPES, $SCAN_QUALITY quality"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
NTYPES=$(tr ',' '\n' <<<"$TYPES" | wc -l | tr -d ' ')
ZONES=$(aws ec2 describe-instance-type-offerings --location-type availability-zone \
  --filters Name=instance-type,Values="$TYPES" --query 'InstanceTypeOfferings[].Location' --output text \
  | tr '\t' '\n' | sort | uniq -c | awk -v n="$NTYPES" '$1 == n {print $2}' | paste -sd, -)
SUBNETS=$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$VPC" Name=availability-zone,Values="$ZONES" \
  Name=map-public-ip-on-launch,Values=true --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
echo "VPC $VPC, zones $ZONES, subnets $SUBNETS"

PARAMS=(VpcId="$VPC" SubnetIds="$SUBNETS" GpuInstanceTypes="$TYPES"
  ScanVcpus="$SCAN_VCPUS" ScanMemoryMiB="$MEMORY" MaxFrames="$FRAMES" SiftFeatures="$FEATURES"
  MaxScansPerDay="${MAX_SCANS_PER_DAY:-30}")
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
