# attendance-backend: project rules for Claude Code

## What this repo is
Three Python 3.12 Lambdas (`functions/<name>/app.py` + `requirements.txt`) and a DynamoDB
table, deployed with AWS SAM (`template.yaml`, x86_64, ap-south-1). API Gateway, the
Lambda authorizer, Cognito and the UI are in a teammate's AWS account, which invokes these
Lambdas cross-account. The contract is in INTEGRATION.md. Keep it updated when routes or
responses change.

## Rules
- Identity = the `sub` claim of the access token in the `Authorization` header. The token
  is decoded **without** signature verification, because the teammate's authorizer already
  verified it and only their API may invoke these functions (`AWS::Lambda::Permission`
  with an exact SourceArn). Never read a userId from the body, query string or path.
- Sign-in time = token `auth_time`. Attendance date/time is server time in IST (fixed +05:30).
- One record per user per day via DynamoDB `ConditionExpression`, never read-then-write.
- CORS: exact-match `ALLOWED_ORIGINS` only, never `*` or `null`.
- Least-privilege IAM on exact ARNs. Never log tokens. Never commit secrets or .env files.
- The CORS and `_token_claims` blocks are copied into each function on purpose (separate
  CodeUri). Change all copies together.

## Workflow
- Branches: `main` (default), `dev` (auto-deploys dev), `prod` (deploys prod after approval).
  Never push directly to dev/prod/main. Use a feature branch and give me the PR link
  `https://github.com/sparshagg03/attendance-backend/compare/<base>...<branch>` with a title
  and description (gh CLI is not installed).
- Before declaring work done: `ruff check .` and `python -m pytest tests -q`.
- Windows: use `python` (not python3) and `sam.cmd` locally (plain `sam` in GitHub Actions).
  No Docker: never `--use-container` or `sam local`. Never use interactive commands
  (`sam deploy --guided`).
- AWS uses the default profile; never pass `--profile`. If the session has expired, stop and ask me to sign in.
