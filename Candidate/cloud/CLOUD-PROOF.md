# Part 2 AWS workflow proof

## Local setup

The AWS project Region is `us-east-2`, and the CLI profile is `take-home`. AWS CLI 2.43.4 and Terraform 1.17.3 are installed. Terraform validated a temporary identity-check configuration with the signed HashiCorp AWS provider 6.75.0.

`aws sts get-caller-identity --profile take-home --region us-east-2` succeeded. Terraform also read `aws_caller_identity` with that profile and reported `No changes`. Read-only API checks passed for Step Functions, Lambda, and DynamoDB. The AWS MCP proxy returned eight tools, and the connection was registered in Codex.

## Lambda worker

`worker.handler` takes `job_id` and `page_no` and writes `area_sqft = page_no * 10` to `RESULTS_TABLE_NAME`. The table uses `job_id` as a string partition key and `page_no` as a numeric sort key. A conditional write keeps the first row for that pair and lets a replay succeed. [DynamoDB PutItem](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_PutItem.html)

Local SDK stub checks verified areas of 10, 20, and 30 sq ft, successful handling of all three simulated duplicates, and propagation of an access-denied error.

## What the smoke run will check

The Step Functions Standard workflow will send pages 1, 2, and 3 to Lambda. After the first execution reaches `SUCCEEDED`, a DynamoDB query by job ID should return exactly three rows with areas of 10, 20, and 30 square feet. The replay will use the same job ID and a new execution name. It should also succeed and return the same rows and values.

## Evidence to collect

- AWS Region and UTC timestamp.
- Commands and output for `terraform fmt -check`, `terraform validate`, and `terraform apply`.
- Commands and output for both executions and the DynamoDB query after each one.
- `terraform destroy` output and a final check that the resources are gone.
- Anything left unverified and one cloud failure mode to test next.
