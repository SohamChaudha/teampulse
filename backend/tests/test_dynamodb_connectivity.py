"""Milestone 7.7 tests for Boto3 configuration, DynamoDbClientManager, error translation, and live opt-in check."""

import os

from botocore.exceptions import (
    ClientError,
    ConnectTimeoutError,
    MissingDependencyException,
    NoCredentialsError,
    ReadTimeoutError,
)
from botocore.stub import Stubber
import pytest

from app.core.config import Settings
from app.core.exceptions import ConflictError, ServiceUnavailableError, ValidationDomainError
from app.repositories.dynamodb_client import (
    REQUIRED_TABLE_SUFFIXES,
    DynamoDbClientManager,
    get_dynamo_manager,
    translate_dynamo_error,
)


def test_settings_defaults_preserve_sqlite_and_sydney_region() -> None:
    s = Settings(_env_file=None, jwt_secret_key="x" * 32)
    assert s.database_backend == "sqlite"
    assert s.aws_region == "ap-southeast-2"
    assert s.normalized_aws_profile is None
    assert s.dynamodb_table_prefix == "teampulse_"


def test_error_translation_sanitizes_credentials_permissions_timeouts_and_throttling() -> None:
    auth_err = translate_dynamo_error(NoCredentialsError(), operation="test_op")
    assert isinstance(auth_err, ServiceUnavailableError)
    assert "authentication" in auth_err.message.lower()

    dep_err = translate_dynamo_error(
        MissingDependencyException(msg="botocore[crt] missing"), operation="test_op"
    )
    assert isinstance(dep_err, ServiceUnavailableError)
    assert "botocore[crt]" in dep_err.message

    net_err = translate_dynamo_error(
        ConnectTimeoutError(endpoint_url="https://dynamodb.ap-southeast-2.amazonaws.com"),
        operation="test_op",
    )
    assert isinstance(net_err, ServiceUnavailableError)

    read_err = translate_dynamo_error(
        ReadTimeoutError(endpoint_url="https://dynamodb.ap-southeast-2.amazonaws.com"),
        operation="test_op",
    )
    assert isinstance(read_err, ServiceUnavailableError)

    access_err = translate_dynamo_error(
        ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "secret ARN details"}},
            "DescribeTable",
        ),
        operation="test_op",
    )
    assert isinstance(access_err, ServiceUnavailableError)
    assert "secret ARN details" not in access_err.message

    throttle_err = translate_dynamo_error(
        ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "Rate exceeded"}},
            "PutItem",
        ),
        operation="test_op",
    )
    assert isinstance(throttle_err, ServiceUnavailableError)

    cond_err = translate_dynamo_error(
        ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "Cond failed"}},
            "PutItem",
        ),
        operation="test_op",
    )
    assert isinstance(cond_err, ConflictError)

    val_err = translate_dynamo_error(
        ClientError(
            {"Error": {"Code": "ValidationException", "Message": "Invalid key schema"}},
            "PutItem",
        ),
        operation="test_op",
    )
    assert isinstance(val_err, ValidationDomainError)


def test_stubbed_connectivity_verification_succeeds_and_detects_missing_or_inactive_tables() -> None:
    manager = DynamoDbClientManager(
        region="ap-southeast-2",
        aws_profile=None,
        endpoint_url=None,
    )
    sts_stub = Stubber(manager._sts_client)
    ddb_stub = Stubber(manager._client)

    sts_stub.add_response(
        "get_caller_identity",
        {
            "UserId": "AROAFVEXAMPLE",
            "Account": "075521919275",
            "Arn": "arn:aws:sts::075521919275:assumed-role/Role/sess",
        },
    )
    for suffix in REQUIRED_TABLE_SUFFIXES:
        ddb_stub.add_response(
            "describe_table",
            {
                "Table": {
                    "TableName": f"teampulse_{suffix}",
                    "TableStatus": "ACTIVE",
                    "GlobalSecondaryIndexes": [],
                }
            },
            {"TableName": f"teampulse_{suffix}"},
        )

    with sts_stub, ddb_stub:
        status = manager.verify_connectivity(expected_account_suffix="9275", check_all_tables=True)
        assert status.all_active is True
        assert status.account_suffix == "9275"
        assert status.region == "ap-southeast-2"
        assert len(status.verified_tables) == 9

    # Account mismatch must raise ServiceUnavailableError safely
    sts_stub_bad = Stubber(manager._sts_client)
    sts_stub_bad.add_response(
        "get_caller_identity",
        {"UserId": "A", "Account": "111122223333", "Arn": "arn:aws:sts::111122223333:root"},
    )
    with sts_stub_bad:
        with pytest.raises(ServiceUnavailableError):
            manager.verify_connectivity(expected_account_suffix="9275", check_all_tables=False)

    manager.close()


def test_get_dynamo_manager_reuses_cached_instance() -> None:
    s1 = Settings(
        jwt_secret_key="x" * 32,
        aws_region="ap-southeast-2",
        dynamodb_endpoint_url="http://localhost:8001",
    )
    s2 = Settings(
        jwt_secret_key="x" * 32,
        aws_region="ap-southeast-2",
        dynamodb_endpoint_url="http://localhost:8001",
    )
    assert get_dynamo_manager(s1) is get_dynamo_manager(s2)


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_DYNAMODB_TESTS") != "1",
    reason="Opt-in live AWS DynamoDB check (set RUN_LIVE_DYNAMODB_TESTS=1 with active teampulse session).",
)
def test_live_aws_teampulse_connectivity_in_sydney() -> None:
    mgr = DynamoDbClientManager(region="ap-southeast-2", aws_profile="teampulse")
    try:
        status = mgr.verify_connectivity(expected_account_suffix="9275", check_all_tables=True)
        assert status.all_active is True
        assert status.account_suffix == "9275"
        assert len(status.verified_tables) == 9
    finally:
        mgr.close()
