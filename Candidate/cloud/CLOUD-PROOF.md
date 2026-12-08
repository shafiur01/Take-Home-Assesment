# Part 2 AWS workflow proof

## What the smoke run will check

The Step Functions Standard workflow will send pages 1, 2, and 3 to Lambda. After the first execution reaches `SUCCEEDED`, a DynamoDB query by job ID should return exactly three rows with areas of 10, 20, and 30 square feet. The replay will use the same job ID and a new execution name. It should also succeed and return the same rows and values.

## Evidence to collect

- AWS Region and UTC timestamp.
- Commands and output for `terraform fmt -check`, `terraform validate`, and `terraform apply`.
- Commands and output for both executions and the DynamoDB query after each one.
- `terraform destroy` output and a final check that the resources are gone.
- Anything left unverified and one cloud failure mode to test next.
