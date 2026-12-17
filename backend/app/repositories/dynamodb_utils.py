"""Shared serialization, pagination, batch retry, GSI security reads, and transaction helpers."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
import random
import time
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from app.core.exceptions import ConflictError, ValidationDomainError
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error


def iso_to_epoch(iso_str: str) -> int:
    """Convert an ISO-8601 timestamp string into Unix epoch integer seconds for DynamoDB TTL."""
    normalized = f"{iso_str[:-1]}+00:00" if iso_str.endswith(("Z", "z")) else iso_str
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def to_dynamo_value(value: Any) -> Any:
    """Convert Python domain types into DynamoDB-safe resource types (`Decimal`, `str`, `int`, `bool`)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, StrEnum):
        return str(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [to_dynamo_value(v) for v in value]
    if isinstance(value, dict):
        return {k: to_dynamo_value(v) for k, v in value.items() if v is not None}
    return value


def to_dynamo_item(data: dict[str, Any]) -> dict[str, Any]:
    """Serialize a top-level item omitting None values cleanly so sparse GSIs never fail."""
    return {k: to_dynamo_value(v) for k, v in data.items() if v is not None}


def from_dynamo_value(value: Any) -> Any:
    """Convert DynamoDB `Decimal` numbers cleanly back into native Python `int` or `float`."""
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, list):
        return [from_dynamo_value(v) for v in value]
    if isinstance(value, dict):
        return {k: from_dynamo_value(v) for k, v in value.items()}
    return value


def query_all(table: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """Execute a DynamoDB Query across all pages (`LastEvaluatedKey`) without Scan."""
    items: list[dict[str, Any]] = []
    params = dict(kwargs)
    try:
        while True:
            resp = table.query(**params)
            items.extend(from_dynamo_value(item) for item in resp.get("Items", []))
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            params["ExclusiveStartKey"] = last_key
        return items
    except Exception as exc:
        raise translate_dynamo_error(exc, operation="query_all") from exc


def batch_get_all(
    manager: DynamoDbClientManager,
    logical_suffix: str,
    keys: list[dict[str, Any]],
    *,
    consistent_read: bool = True,
) -> list[dict[str, Any]]:
    """BatchGetItem across >100 keys with jittered UnprocessedKeys retries."""
    if not keys:
        return []
    table_name = manager.table_name(logical_suffix)
    collected: list[dict[str, Any]] = []

    try:
        for i in range(0, len(keys), 100):
            pending: dict[str, Any] = {
                table_name: {"Keys": keys[i : i + 100], "ConsistentRead": consistent_read}
            }
            attempt = 0
            while pending:
                resp = manager.resource.batch_get_item(RequestItems=pending)
                for row in resp.get("Responses", {}).get(table_name, []):
                    collected.append(from_dynamo_value(row))
                unprocessed = resp.get("UnprocessedKeys", {})
                if not unprocessed:
                    break
                attempt += 1
                if attempt >= 5:
                    raise RuntimeError("BatchGetItem exceeded retry budget with UnprocessedKeys.")
                time.sleep(min(0.05 * (2**attempt) + random.uniform(0, 0.03), 1.0))
                pending = unprocessed
        return collected
    except Exception as exc:
        raise translate_dynamo_error(exc, operation=f"batch_get:{logical_suffix}") from exc


def get_item_strong(
    table: Any, *, pk: str, sk: str
) -> dict[str, Any] | None:
    """Strongly consistent base-table GetItem."""
    try:
        resp = table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True)
        item = resp.get("Item")
        return from_dynamo_value(item) if item else None
    except Exception as exc:
        raise translate_dynamo_error(exc, operation="get_item_strong") from exc


def resolve_single_via_keys_gsi(
    manager: DynamoDbClientManager,
    logical_suffix: str,
    *,
    index_name: str,
    key_condition: Any,
) -> dict[str, Any] | None:
    """Resolve (pk, sk) via a KEYS_ONLY GSI, then perform Strongly Consistent base GetItem."""
    table = manager.table(logical_suffix)
    rows = query_all(
        table,
        IndexName=index_name,
        KeyConditionExpression=key_condition,
        Limit=1,
    )
    if not rows:
        return None
    first = rows[0]
    return get_item_strong(table, pk=first["pk"], sk=first["sk"])


def resolve_many_via_keys_gsi(
    manager: DynamoDbClientManager,
    logical_suffix: str,
    *,
    index_name: str,
    key_condition: Any,
) -> list[dict[str, Any]]:
    """Resolve (pk, sk) keys via KEYS_ONLY GSI then BatchGetItem with ConsistentRead=True."""
    table = manager.table(logical_suffix)
    key_rows = query_all(
        table,
        IndexName=index_name,
        KeyConditionExpression=key_condition,
    )
    if not key_rows:
        return []
    seen: set[tuple[str, str]] = set()
    unique_keys: list[dict[str, Any]] = []
    for row in key_rows:
        pair = (row["pk"], row["sk"])
        if pair not in seen:
            seen.add(pair)
            unique_keys.append({"pk": pair[0], "sk": pair[1]})
    return batch_get_all(manager, logical_suffix, unique_keys, consistent_read=True)


class TransactionCancelledDomainError(ConflictError):
    """ConflictError carrying structured DynamoDB TransactionCanceledException CancellationReasons."""

    def __init__(self, message: str, reasons: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.reasons = reasons


def transact_write(
    manager: DynamoDbClientManager,
    transact_items: list[dict[str, Any]],
    *,
    operation: str = "transact_write",
    conflict_message: str = "Concurrent update or uniqueness conflict detected.",
) -> None:
    """Execute DynamoDB TransactWriteItems (`<= 100` items) with Resource serializer & reason mapping."""
    if not transact_items:
        return
    if len(transact_items) > 100:
        raise ValidationDomainError(
            f"Transaction size ({len(transact_items)}) exceeds DynamoDB 100-item transaction limit."
        )

    from boto3.dynamodb.types import TypeSerializer

    ts = TypeSerializer()

    def _serialize_map(m: dict[str, Any]) -> dict[str, Any]:
        return {k: ts.serialize(to_dynamo_value(v)) for k, v in m.items() if v is not None}

    wire_items: list[dict[str, Any]] = []
    for entry in transact_items:
        out_entry: dict[str, Any] = {}
        for op_name in ("Put", "Update", "Delete", "ConditionCheck"):
            if op_name not in entry:
                continue
            spec = dict(entry[op_name])
            if "Item" in spec:
                spec["Item"] = _serialize_map(spec["Item"])
            if "Key" in spec:
                spec["Key"] = _serialize_map(spec["Key"])
            if "ExpressionAttributeValues" in spec:
                spec["ExpressionAttributeValues"] = _serialize_map(spec["ExpressionAttributeValues"])
            out_entry[op_name] = spec
        wire_items.append(out_entry)

    try:
        manager.client.transact_write_items(TransactItems=wire_items)
    except ClientError as exc:
        err = exc.response.get("Error", {})
        if err.get("Code") == "TransactionCanceledException":
            reasons = exc.response.get("CancellationReasons", [])
            raise TransactionCancelledDomainError(conflict_message, reasons) from exc
        raise translate_dynamo_error(exc, operation=operation) from exc
    except Exception as exc:
        raise translate_dynamo_error(exc, operation=operation) from exc
