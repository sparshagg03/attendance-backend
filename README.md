# attendance-backend

Backend Lambdas for the attendance system. They're invoked cross-account by a teammate's
API Gateway, which runs the Cognito Lambda authorizer. See [INTEGRATION.md](INTEGRATION.md)
for the contract.

| Function          | Route                                         | Does |
|-------------------|-----------------------------------------------|------|
| `mark_attendance` | `POST /attendance`                            | Marks today (IST) once per user. Stores `signInAt` (token `auth_time`) and `markedAt` (server time) |
| `get_history`     | `GET /attendance/history?days=N`              | The caller's history, newest first |
| `cors_preflight`  | `OPTIONS /attendance`, `/attendance/history`  | CORS preflight against an exact origin allow-list |

DynamoDB table `attendance-backend-<env>-attendance`: PK `userId` (token `sub`), SK `date`
(`YYYY-MM-DD` IST). A `ConditionExpression` enforces one row per user per day. That row is
also the history entry.

## Branches and environments

| Branch | Deploys to | Notes |
|--------|------------|-------|
| `dev`  | stack `attendance-backend-dev`  | Deploys automatically on push |
| `prod` | stack `attendance-backend-prod` | Needs approval in the `prod` GitHub Environment |
| `main` | (nothing) | Default branch, kept in sync with `prod` |

Flow: feature branch → PR to `dev` → PR `dev` → `prod` → PR `prod` → `main`.
CI (ruff, pytest, `sam validate --lint`, `sam build`) runs on every PR.

## One-time setup

1. **Bootstrap stack** (OIDC provider, artifact bucket, deploy role):
   ```bash
   aws cloudformation deploy --stack-name attendance-backend-bootstrap \
     --template-file bootstrap/github-oidc-role.yaml \
     --capabilities CAPABILITY_NAMED_IAM --region ap-south-1
   # add --parameter-overrides CreateOidcProvider=false if the GitHub OIDC provider already exists
   aws cloudformation describe-stacks --stack-name attendance-backend-bootstrap \
     --region ap-south-1 --query "Stacks[0].Outputs" --output table
   ```
2. **GitHub → Settings → Environments**: create `dev` and `prod`.
   - Under deployment branches, allow only `dev` for the `dev` environment and only `prod` for `prod`.
   - On `prod`, add a required reviewer.
   - Add these **variables** (not secrets; none of them is a secret) to each environment:

   | Variable | Example |
   |---|---|
   | `AWS_DEPLOY_ROLE_ARN` | bootstrap output `DeployRoleArn` |
   | `ARTIFACT_BUCKET` | bootstrap output `ArtifactBucketName` |
   | `API_ACCOUNT_ID` | teammate's 12-digit account ID |
   | `API_ID` | teammate's REST API ID |
   | `API_STAGE` | `dev` / `prod` |
   | `API_REGION` | `ap-south-1` (optional) |
   | `ALLOWED_ORIGINS` | `http://<ui-bucket>.s3-website.ap-south-1.amazonaws.com,http://localhost:4200` (no localhost on prod) |

3. Push to `dev`. The workflow prints the function ARNs. Send them to your teammate.

## Local development

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest tests -q
sam.cmd validate --lint
sam.cmd build
```

The deploy role is scoped to `attendance-backend-dev-*` / `attendance-backend-prod-*` resource
names. Name-prefix patterns can't be avoided for a role that creates resources, and
`logs:DescribeLogGroups` can't be scoped to a single log group. Every other resource is an exact ARN.
