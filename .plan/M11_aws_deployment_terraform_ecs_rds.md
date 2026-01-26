# Milestone 11 — AWS deployment (Terraform, ECS Fargate, RDS)

## Goal
Provide a complete AWS deployment for creators/maintainers:
- ECS Fargate services for:
  - proxy-api
  - dispatcher-api
  - worker
  - downstream-sim (optional in AWS; but keep it for demo parity)
  - otel-collector (sidecar or service)
- RDS Postgres
- ALB for APIs
- Observability:
  - simplest: run Prometheus + Grafana + Tempo on ECS too (costly but self-contained)
  - alternative: use AWS-managed services (fine, but increases complexity)

This milestone is “supported path” for maintainers; users can ignore it.

## Non-goals
- Multi-region
- Autoscaling policies (optional)
- Production-hard security (good defaults only)

## Directory layout
Create:
```
infra/aws/
  README.md
  terraform/
    main.tf
    variables.tf
    outputs.tf
    versions.tf
    vpc.tf
    ecs.tf
    ecr.tf
    rds.tf
    alb.tf
    iam.tf
    logs.tf
```

## High-level approach (prescriptive)
- Use Terraform
- Build and push images to ECR (one repository per service OR one repo with tags)
- ECS Cluster with Fargate
- RDS Postgres in private subnets
- ALB in public subnets
- Security groups:
  - ALB allows inbound 80/443
  - API services allow inbound from ALB only
  - Worker has no inbound
  - RDS allows inbound from services SG only

## Implementation steps

### Step 1 — Terraform foundation
- providers: aws
- remote state recommended (S3 + DynamoDB), but allow local state for first pass
- create VPC with:
  - 2 public subnets
  - 2 private subnets
  - NAT gateway (required for private subnets to pull images)
- outputs: VPC ID, subnet IDs

### Step 2 — ECR repos
Create ECR repos:
- `rrlab-proxy-api`
- `rrlab-dispatcher-api`
- `rrlab-worker`
- `rrlab-downstream-sim`
- (optional) `rrlab-otel-collector`
- Provide `infra/aws/README.md` with build/push commands.

### Step 3 — RDS Postgres
- engine: postgres
- instance class: small (e.g. db.t4g.micro)
- db name/user/pass from terraform variables (use sensitive)
- store secret in AWS Secrets Manager (recommended) OR terraform variables (less ideal)
- security group restricted

### Step 4 — ECS task definitions
For each service:
- container image from ECR
- env vars:
  - `RRLAB_POSTGRES_DSN` (for dispatcher/worker)
  - `RRLAB_DOWNSTREAM_BASE_URL` (proxy)
  - `RRLAB_OTEL_EXPORTER_OTLP_ENDPOINT` (to collector)
- logging: awslogs to CloudWatch

OTEL collector:
- simplest: run one “otel-collector service” in ECS and point apps to it.
- better: sidecar in each task definition (more config, more resilient).

Pick one and document in README. Start with service-mode.

### Step 5 — ALB
- target group for proxy-api
- target group for dispatcher-api
- listeners:
  - 80 → forward based on path:
    - `/proxy/*` → proxy target
    - `/events/*` → dispatcher target
  - or use separate hostnames (optional)

### Step 6 — Observability on AWS
Prescriptive “self-contained” option:
- Run Prometheus + Grafana + Tempo on ECS too.
- Expose Grafana via ALB (authenticated? optional)
- Prometheus scrapes ECS services via Service Discovery is non-trivial; simplest:
  - static scrape targets using ECS service discovery / Cloud Map
  - or run everything in one VPC with fixed DNS names via Cloud Map

Alternative:
- Use AWS-managed metrics/traces (CloudWatch + X-Ray). This diverges from local story; only do if required.

For this lab, prefer self-contained to preserve parity with local dashboards.

### Step 7 — Smoke deployment script
Add:
- `make aws-init`
- `make aws-apply`
- `make aws-destroy`
- `make aws-push-images`

Document required AWS env vars.

## Acceptance criteria
1. `terraform apply` brings up:
   - dispatcher-api reachable via ALB
   - proxy-api reachable via ALB
2. dispatcher can ingest events and worker delivers them (to downstream-sim service).
3. Grafana reachable and shows basic dashboard.

## Pitfalls
- NAT gateway is required for private subnets to pull ECR images.
- ECS service discovery for Prometheus scraping is the hardest part; keep it simple.
- Costs: NAT + ALB + RDS will cost money; document that clearly.

## Suggested commit message
`M11: add AWS Terraform deployment (ECS Fargate + RDS + ALB + observability)`
