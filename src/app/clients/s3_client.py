"""
S3 / SQS Client Factory
=======================
Dựng boto3 client cho S3 và SQS dùng chung 1 cấu hình (``settings``) — dùng bởi
cả ``S3WatchService`` (long-poll SQS) lẫn ``IngestWorker`` (fetch object S3).

LocalStack vs AWS thật: CHỈ khác ``s3_endpoint_url`` (rỗng = AWS thật, cần IAM
credentials thật) — code gọi boto3 giống hệt nhau, không phân biệt.
"""

from __future__ import annotations

import boto3

from app.core.config import settings


def _client_kwargs() -> dict:
    kwargs: dict = {
        "region_name": settings.s3_region,
        "aws_access_key_id": settings.s3_access_key_id,
        "aws_secret_access_key": settings.s3_secret_access_key,
    }
    if settings.s3_endpoint_url:
        kwargs["endpoint_url"] = settings.s3_endpoint_url
    return kwargs


def get_s3_client():
    return boto3.client("s3", **_client_kwargs())


def get_sqs_client():
    return boto3.client("sqs", **_client_kwargs())
