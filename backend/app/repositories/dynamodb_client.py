"""Reusable Boto3 session, DynamoDB client/resource manager, and safe error translation."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    CredentialRetrievalError,
    EndpointConnectionError,
    MissingDependencyException,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    ReadTimeoutError,
)

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    ConflictError,
    ServiceUnavailableError,
    ValidationDomainError,
)
from app.core.logging import audit_log

REQUIRED_TABLE_SUFFIXES: tuple[str, ...] = (
    "users",
    "teams",
    "players",
    "matches",
    "performances",
    "training_sessions",
    "schedules",
    "ai_conversations",
    "training_plans",
)

_RETRYABLE_THROTTLE_CODES = {
    "ProvisionedThroughputExceededException",
    "ThrottlingException",
    "RequestLimitExceeded",
    "InternalServerError",
    "ServiceUnavailable",
}


def translate_dynamo_error(exc: Exception, *, operation: str = "database_operation") -> AppError:
    """
    Convert Botocore/DynamoDB errors into safe domain exceptions without leaking credentials or internals.
    """
    if isinstance(exc, AppError):
        return exc

    if isinstance(exc, (NoCredentialsError, PartialCredentialsError, CredentialRetrievalError, ProfileNotFound)):
        audit_log("dynamodb_auth_error", operation=operation, error_type=type(exc).__name__)
        return ServiceUnavailableError(
            "Cloud database authentication is unavailable or expired. Verify AWS IAM role or renew `aws login`."
        )

    if isinstance(exc, MissingDependencyException):
        audit_log("dynamodb_dependency_error", operation=operation, error_type=type(exc).__name__)
        return ServiceUnavailableError(
            "Cloud database client dependency is missing (`botocore[crt]` required for AWS login profile)."
        )

    if isinstance(exc, (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError)):
        audit_log("dynamodb_network_error", operation=operation, error_type=type(exc).__name__)
        return ServiceUnavailableError(
            "Cloud database connection timed out or is unreachable."
        )

    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code = str(err.get("Code", "UnknownClientError"))
        if code in {"ConditionalCheckFailedException", "TransactionCanceledException"}:
            return ConflictError("Data conflict or concurrent update detected.")
        if code == "ValidationException":
            audit_log("dynamodb_validation_error", operation=operation, error_code=code)
            return ValidationDomainError("Database request validation failed.")
        if code == "TransactionConflictException":
            return ConflictError("Concurrent transaction conflict detected. Please retry.")
        if code in _RETRYABLE_THROTTLE_CODES:
            audit_log("dynamodb_throttled", operation=operation, error_code=code)
            return ServiceUnavailableError("Cloud database capacity is temporarily busy. Please retry.")
        if code in {
            "AccessDeniedException",
            "UnrecognizedClientException",
            "ExpiredTokenException",
            "ExpiredToken",
            "InvalidClientTokenId",
        }:
            audit_log("dynamodb_access_denied", operation=operation, error_code=code)
            return ServiceUnavailableError("Cloud database access denied or session expired.")
        if code == "ResourceNotFoundException":
            audit_log("dynamodb_resource_missing", operation=operation, error_code=code)
            return ServiceUnavailableError("Required cloud database table or index is unavailable.")
        audit_log("dynamodb_client_error", operation=operation, error_code=code)
        return ServiceUnavailableError("Cloud database operation failed.")

    if isinstance(exc, BotoCoreError):
        audit_log("dynamodb_botocore_error", operation=operation, error_type=type(exc).__name__)
        return ServiceUnavailableError("Cloud database service error.")

    audit_log("dynamodb_unexpected_error", operation=operation, error_type=type(exc).__name__)
    return ServiceUnavailableError("Unexpected cloud database error.")


@dataclass
class DynamoConnectivityStatus:
    """Sanitized status report returned by verify_connectivity (never contains secrets)."""

    account_suffix: str | None
    region: str
    profile_mode: str
    endpoint_url: str | None
    verified_tables: list[str]
    all_active: bool


class DynamoDbClientManager:
    """Reusable Boto3 session, DynamoDB client, and Table resource accessor."""

    def __init__(
        self,
        *,
        region: str,
        table_prefix: str = "teampulse_",
        aws_profile: str | None = None,
        endpoint_url: str | None = None,
        connect_timeout: int = 5,
        read_timeout: int = 10,
        max_retries: int = 3,
    ) -> None:
        self.region = region
        self.table_prefix = table_prefix
        self.aws_profile = (aws_profile or "").strip() or None
        self.endpoint_url = (endpoint_url or "").strip() or None

        self._botocore_config = Config(
            region_name=self.region,
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
            retries={"max_attempts": max_retries, "mode": "adaptive"},
            max_pool_connections=25,
        )
        session_kwargs: dict[str, Any] = {"region_name": self.region}
        if self.aws_profile:
            # Never auto-fallback to the default CLI profile unless explicitly configured
            session_kwargs["profile_name"] = self.aws_profile
        self._session = boto3.Session(**session_kwargs)

        client_kwargs: dict[str, Any] = {"config": self._botocore_config}
        if self.endpoint_url:
            client_kwargs["endpoint_url"] = self.endpoint_url

        self._client = self._session.client("dynamodb", **client_kwargs)
        self._resource = self._session.resource("dynamodb", **client_kwargs)
        self._sts_client = self._session.client("sts", config=self._botocore_config)

    @property
    def client(self) -> Any:
        return self._client

    @property
    def resource(self) -> Any:
        return self._resource

    def table_name(self, logical_suffix: str) -> str:
        """Resolve prefixed physical table name (e.g. 'users' -> 'teampulse_users')."""
        return f"{self.table_prefix}{logical_suffix}"

    def table(self, logical_suffix: str) -> Any:
        """Return Boto3 DynamoDB Table resource for a logical TeamPulse entity table."""
        return self._resource.Table(self.table_name(logical_suffix))

    def verify_connectivity(
        self,
        *,
        expected_account_suffix: str | None = None,
        check_all_tables: bool = True,
    ) -> DynamoConnectivityStatus:
        """
        Verify IAM/login authentication, region, and availability of TeamPulse tables.
        """
        account_suffix: str | None = None
        try:
            if not self.endpoint_url:
                ident = self._sts_client.get_caller_identity()
                account_id = str(ident.get("Account", ""))
                account_suffix = account_id[-4:] if len(account_id) >= 4 else account_id
                if expected_account_suffix and account_suffix != expected_account_suffix:
                    raise ServiceUnavailableError(
                        f"Authenticated AWS account (*{account_suffix}) does not match expected target."
                    )

            verified: list[str] = []
            suffixes = REQUIRED_TABLE_SUFFIXES if check_all_tables else ("users",)
            for suffix in suffixes:
                tname = self.table_name(suffix)
                desc = self._client.describe_table(TableName=tname)["Table"]
                if desc.get("TableStatus") != "ACTIVE":
                    raise ServiceUnavailableError(
                        f"DynamoDB table '{tname}' is not ACTIVE (status: {desc.get('TableStatus')})."
                    )
                for gsi in desc.get("GlobalSecondaryIndexes", []):
                    if gsi.get("IndexStatus") != "ACTIVE":
                        raise ServiceUnavailableError(
                            f"DynamoDB index '{gsi.get('IndexName')}' on '{tname}' is not ACTIVE."
                        )
                verified.append(tname)

            return DynamoConnectivityStatus(
                account_suffix=account_suffix,
                region=self.region,
                profile_mode=self.aws_profile or "iam_role_or_env",
                endpoint_url=self.endpoint_url,
                verified_tables=verified,
                all_active=True,
            )
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="verify_connectivity") from exc

    def close(self) -> None:
        """Close underlying botocore HTTP pools gracefully on shutdown."""
        for obj in (self._client, self._sts_client):
            close_fn = getattr(obj, "close", None)
            if callable(close_fn):
                close_fn()


@lru_cache
def _cached_dynamo_manager(
    region: str,
    table_prefix: str,
    aws_profile: str | None,
    endpoint_url: str | None,
    connect_timeout: int,
    read_timeout: int,
    max_retries: int,
) -> DynamoDbClientManager:
    return DynamoDbClientManager(
        region=region,
        table_prefix=table_prefix,
        aws_profile=aws_profile,
        endpoint_url=endpoint_url,
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        max_retries=max_retries,
    )


def get_dynamo_manager(settings: Settings) -> DynamoDbClientManager:
    """Return a cached DynamoDbClientManager configured from application settings."""
    return _cached_dynamo_manager(
        region=settings.aws_region,
        table_prefix=settings.dynamodb_table_prefix,
        aws_profile=settings.normalized_aws_profile,
        endpoint_url=(settings.dynamodb_endpoint_url or "").strip() or None,
        connect_timeout=settings.dynamodb_connect_timeout_seconds,
        read_timeout=settings.dynamodb_read_timeout_seconds,
        max_retries=settings.dynamodb_max_retries,
    )
