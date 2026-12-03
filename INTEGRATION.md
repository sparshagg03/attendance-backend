# Integration contract: attendance-backend ↔ API Gateway / UI (teammate's account)

The backend Lambdas and the DynamoDB table live in **my** AWS account. API Gateway,
the Lambda authorizer, Cognito and the S3-hosted Angular UI live in **yours**. Your API
invokes my Lambdas cross-account.

## Routes to create on your REST API

| Method | Path                  | Authorizer               | Integration (Lambda **proxy**) |
|--------|-----------------------|--------------------------|--------------------------------|
| POST   | `/attendance`         | your Lambda authorizer   | `MarkAttendanceFunctionArn`    |
| GET    | `/attendance/history` | your Lambda authorizer   | `GetHistoryFunctionArn`        |
| OPTIONS| `/attendance`         | **NONE**                 | `CorsPreflightFunctionArn`     |
| OPTIONS| `/attendance/history` | **NONE**                 | `CorsPreflightFunctionArn`     |

- Use the **dev** ARNs on your dev stage and the **prod** ARNs on your prod stage. I'll send
  you the ARNs from the stack outputs. They look like this:
  `arn:aws:lambda:ap-south-1:<MY_ACCOUNT_ID>:function:attendance-backend-<env>-mark-attendance`
  (`-get-history` and `-cors-preflight` for the others).
- The integration type must be **Lambda proxy** (`AWS_PROXY`). Paths and methods must match
  exactly. My resource policy only allows
  `arn:aws:execute-api:<region>:<YOUR_ACCOUNT_ID>:<API_ID>/<STAGE>/<METHOD>/<path>`
  for those four method/path pairs.
- When you pick a Lambda from another account, the console may say it **can't add the invoke
  permission**. You can ignore that, because my CloudFormation stack already grants it.

## Authentication

- The UI sends the Cognito **access token** (not the ID token) as
  `Authorization: Bearer <access_token>`.
- Your authorizer **must fully verify** that token: RS256 signature against the JWKS, `exp`,
  `iss`, `token_use == "access"` and `client_id`. My Lambdas **don't verify it again**. They
  only decode it to read:
  - `sub` → the user ID (a user can only mark or read their own attendance)
  - `auth_time` → the sign-in time shown in the history
- The `Authorization` header must reach the Lambda unchanged. Proxy integration forwards it
  by default, so don't strip or map it.

## CORS

- My Lambdas return `Access-Control-Allow-Origin` only for exact origins on the allow-list
  (your S3 website URL, e.g. `http://<bucket>.s3-website.ap-south-1.amazonaws.com`, plus
  `http://localhost:4200` on dev). Never `*`.
- Preflight allows methods `GET,POST,OPTIONS` and headers `Authorization,Content-Type`.
- Errors produced by API Gateway itself (for example authorizer 401/403) never reach my
  Lambdas. Add CORS headers to your **Gateway Responses** `DEFAULT_4XX` and `DEFAULT_5XX`,
  or the browser will hide those errors from the UI.

## Responses (for the UI)

`POST /attendance` (no body needed; any body is ignored)
- `201` `{"date":"2026-12-03","signInAt":"2026-12-03T09:00:00+05:30","markedAt":"2026-12-03T09:45:12+05:30"}`
- `409` `{"message":"Already marked today"}` (one mark per user per IST day)
- `401` `{"message":"Unauthorized"}` (header missing or token undecodable)

`GET /attendance/history?days=30` (`days` is optional, 1–366, default 30)
- `200` `{"items":[{"date":"2026-12-03","signInAt":"…+05:30","markedAt":"…+05:30"}, …]}` newest first
- `400` when `days` is invalid

All times are ISO-8601 in IST (`+05:30`). `signInAt` is when the user signed in to Cognito
(`auth_time`; it stays the same when tokens are refreshed). `markedAt` is the server time
of the click.

## What I need from you

1. Your AWS account ID
2. REST API ID and the stage names (dev / prod)
3. API region (assumed `ap-south-1`)
4. The S3 website URL(s) of the UI for each stage
