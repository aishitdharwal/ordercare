# Bedrock Knowledge Base on Aurora PostgreSQL — provisioning steps

Not executed by this pass (see the top-level plan: AWS provisioning that
spends real money or touches root credentials unattended was deliberately
left for a human to run and verify). This is the exact sequence to run
before `deploy/kb_retriever.py` will return anything but an honest gap.

## 1. Aurora Serverless v2, PostgreSQL, pgvector

Plain RDS PostgreSQL (what `deploy/rds_retriever.py`/`rds_seed.py` used) is
**not** a supported Knowledge Bases vector store — this must be Aurora.

```bash
aws rds create-db-cluster \
  --db-cluster-identifier ordercare-kb-aurora \
  --engine aurora-postgresql --engine-version 16.4 \
  --engine-mode provisioned --serverless-v2-scaling-configuration MinCapacity=0.5,MaxCapacity=2 \
  --master-username ordercare_kb --manage-master-user-password \
  --vpc-security-group-ids <SG_ID> --db-subnet-group-name <SUBNET_GROUP>

aws rds create-db-instance \
  --db-instance-identifier ordercare-kb-aurora-instance \
  --db-cluster-identifier ordercare-kb-aurora \
  --engine aurora-postgresql --db-instance-class db.serverless
```

Connect and enable pgvector + create the schema Bedrock KB expects
(a `bedrock_integration` schema + table with a `vector` column, an HNSW or
IVFFlat index, and the four metadata columns Knowledge Bases requires —
follow the exact DDL in AWS's "Create Aurora database for a Knowledge Base"
docs, since the schema Bedrock KB syncs against has to match its own
managed sync process, not this repo's ad-hoc `policy_docs` table from
`rds_seed.py`):

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA bedrock_integration;
CREATE ROLE bedrock_user WITH PASSWORD '<...>' LOGIN;
GRANT ALL ON SCHEMA bedrock_integration TO bedrock_user;
CREATE TABLE bedrock_integration.policy_docs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    embedding vector(1024),
    chunks text,
    metadata json
);
CREATE INDEX ON bedrock_integration.policy_docs
  USING hnsw (embedding vector_cosine_ops);
```

## 2. S3 data source

Knowledge Bases ingests from S3, not a local filesystem — upload
`policy_docs/*.md` there first:

```bash
aws s3 mb s3://ordercare-policy-docs-<ACCOUNT_ID>
aws s3 sync policy_docs/ s3://ordercare-policy-docs-<ACCOUNT_ID>/policy_docs/
```

## 3. Create the Knowledge Base + data source

```bash
aws bedrock-agent create-knowledge-base \
  --name ordercare-policy-kb \
  --role-arn arn:aws:iam::<ACCOUNT_ID>:role/ordercareKBRole \
  --knowledge-base-configuration '{
    "type": "VECTOR",
    "vectorKnowledgeBaseConfiguration": {
      "embeddingModelArn": "arn:aws:bedrock:ap-south-1::foundation-model/amazon.titan-embed-text-v2:0"
    }
  }' \
  --storage-configuration '{
    "type": "RDS",
    "rdsConfiguration": {
      "resourceArn": "<AURORA_CLUSTER_ARN>",
      "credentialsSecretArn": "<SECRETS_MANAGER_ARN>",
      "databaseName": "postgres",
      "tableName": "bedrock_integration.policy_docs",
      "fieldMapping": {
        "primaryKeyField": "id", "vectorField": "embedding",
        "textField": "chunks", "metadataField": "metadata"
      }
    }
  }'

aws bedrock-agent create-data-source \
  --knowledge-base-id <KB_ID> --name ordercare-policy-docs \
  --data-source-configuration '{
    "type": "S3",
    "s3Configuration": {"bucketArn": "arn:aws:s3:::ordercare-policy-docs-<ACCOUNT_ID>"}
  }'
```

## 4. Sync (ingest)

```bash
aws bedrock-agent start-ingestion-job --knowledge-base-id <KB_ID> --data-source-id <DS_ID>
aws bedrock-agent get-ingestion-job --knowledge-base-id <KB_ID> --data-source-id <DS_ID> --ingestion-job-id <JOB_ID>
```

## 5. Wire it up

```bash
export BEDROCK_KB_ID=<KB_ID>
export ORDERCARE_RETRIEVER_BACKEND=kb   # deploy/agentcore/app.py's default already
```

## 6. Verify the migration actually happened, not just that it answers

Per the brief's explicit instruction: don't trust "still returns answers"
as proof. Two checks, both real:

1. **Point kb_retriever.py at an empty/unsynced KB first** (create the KB,
   skip step 4) and confirm every query honest-gaps — proves the code path
   is genuinely hitting the KB, not silently falling through to something
   else.
2. **After a real sync, run the honest-gap check itself**: the customs-fees
   question (`eval/fixtures/04_honest_gap_customs.json`) must still return
   nothing. `HONEST_GAP_MIN_SCORE` in `kb_retriever.py` is an unverified
   placeholder (documented in that file's own docstring) — re-tune it
   against this KB's real relevance-score distribution using the same
   4-covered/2-uncovered methodology `retriever.py`'s own tuning notes
   describe, don't assume 0.40 transfers from a different backend's
   scoring.

## 7. Retire the RDS path

Once both checks pass, set `ORDERCARE_RETRIEVER_BACKEND=kb` as the
permanent default (already is), remove the `rds` branch from
`deploy/agentcore/app.py`, and tear down the plain-RDS instance
`rds_seed.py`/`rds_retriever.py` used — per the brief, this migration
retires the old path, it doesn't run both indefinitely.
