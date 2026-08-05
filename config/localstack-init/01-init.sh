#!/bin/bash
# Chạy TỰ ĐỘNG bởi LocalStack khi container "ready" (mount vào
# /etc/localstack/init/ready.d/ trong docker-compose.yml).
#
# Tạo bucket S3 + queue SQS + gắn S3 Event Notification -> SQS (ObjectCreated/
# ObjectRemoved) — đây là phần "webhook" của S3: mọi thay đổi trong bucket tự
# động đẩy message vào queue, KHÔNG cần ta tự poll bucket để tìm thay đổi.
set -euo pipefail

BUCKET="${S3_BUCKET_NAME:-documents}"
QUEUE="${S3_QUEUE_NAME:-document-events}"

echo "[localstack-init] Tạo bucket s3://$BUCKET ..."
awslocal s3 mb "s3://$BUCKET" 2>/dev/null || echo "[localstack-init] Bucket đã tồn tại, bỏ qua."

echo "[localstack-init] Tạo queue $QUEUE ..."
awslocal sqs create-queue --queue-name "$QUEUE" >/dev/null 2>&1 || echo "[localstack-init] Queue đã tồn tại, bỏ qua."

QUEUE_URL=$(awslocal sqs get-queue-url --queue-name "$QUEUE" --query 'QueueUrl' --output text)
QUEUE_ARN=$(awslocal sqs get-queue-attributes --queue-url "$QUEUE_URL" --attribute-names QueueArn --query 'Attributes.QueueArn' --output text)

echo "[localstack-init] Gắn policy cho phép S3 gửi message vào queue $QUEUE_ARN ..."
awslocal sqs set-queue-attributes --queue-url "$QUEUE_URL" --attributes '{
  "Policy": "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":\"*\",\"Action\":\"sqs:SendMessage\",\"Resource\":\"'"$QUEUE_ARN"'\",\"Condition\":{\"ArnLike\":{\"aws:SourceArn\":\"arn:aws:s3:*:*:'"$BUCKET"'\"}}}]}"
}'

echo "[localstack-init] Gắn S3 Event Notification (ObjectCreated/ObjectRemoved) -> SQS ..."
awslocal s3api put-bucket-notification-configuration --bucket "$BUCKET" --notification-configuration '{
  "QueueConfigurations": [
    {
      "QueueArn": "'"$QUEUE_ARN"'",
      "Events": ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"]
    }
  ]
}'

echo "[localstack-init] Xong: bucket=$BUCKET queue=$QUEUE (arn=$QUEUE_ARN) đã nối real-time."
