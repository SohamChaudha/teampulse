"""High-fidelity in-memory AWS DynamoDB engine for fast unit and contract tests."""

from __future__ import annotations

import copy
from decimal import Decimal
import re
import threading
from typing import Any

from boto3.dynamodb.conditions import (
    And,
    Attr,
    BeginsWith,
    Between,
    ConditionBase,
    Equals,
    GreaterThanEquals,
    Key,
    LessThanEquals,
)
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

from app.repositories.dynamodb_client import DynamoDbClientManager, DynamoConnectivityStatus
from app.repositories.dynamodb_utils import to_dynamo_value

# Mirror exact Phase 7.6 GSI definitions from infrastructure/dynamodb/definitions/
_TABLE_GSIS: dict[str, dict[str, tuple[str, str | None, str]]] = {
    "teampulse_users": {
        "user-directory-index": ("entity_type", "directory_sort_key", "ALL"),
        "user-refresh-index": ("refresh_user_id", "expires_at", "KEYS_ONLY"),
    },
    "teampulse_teams": {
        "sport-index": ("sport_type", "created_at", "ALL"),
        "user-teams-index": ("member_user_id", "team_id", "KEYS_ONLY"),
    },
    "teampulse_players": {
        "player-id-index": ("player_id", None, "KEYS_ONLY"),
        "user-id-index": ("linked_user_id", None, "KEYS_ONLY"),
    },
    "teampulse_matches": {
        "team-match-time-index": ("team_id", "start_time", "ALL"),
        "opp-match-time-index": ("opponent_team_id", "start_time", "ALL"),
    },
    "teampulse_performances": {
        "player-perf-index": ("player_id", "perf_sort_key", "ALL"),
        "team-perf-index": ("team_id", "team_perf_sort_key", "ALL"),
    },
    "teampulse_training_sessions": {
        "team-session-time-index": ("team_id", "start_time", "ALL"),
        "player-attendance-index": ("player_id", "att_sort_key", "ALL"),
    },
    "teampulse_schedules": {},
    "teampulse_ai_conversations": {
        "user-conv-index": ("user_id", "conv_updated_at", "ALL"),
        "action-id-index": ("action_id", None, "KEYS_ONLY"),
    },
    "teampulse_training_plans": {
        "plan-id-index": ("plan_id", None, "KEYS_ONLY"),
        "player-plans-index": ("player_id", "updated_at", "KEYS_ONLY"),
    },
}


def _resolve_name(token: str, names: dict[str, str] | None) -> str:
    token = token.strip()
    if names and token in names:
        return names[token]
    return token


def _resolve_val(token: str, values: dict[str, Any] | None) -> Any:
    token = token.strip()
    if values and token in values:
        return values[token]
    raise KeyError(f"Unbound expression value '{token}' in values={values}")


def _eval_condition(
    expr: str | None,
    item: dict[str, Any] | None,
    names: dict[str, str] | None = None,
    values: dict[str, Any] | None = None,
) -> bool:
    if not expr or not expr.strip():
        return True
    or_groups = [g.strip() for g in re.split(r"\s+OR\s+", expr.strip(), flags=re.IGNORECASE)]
    if len(or_groups) > 1:
        return any(_eval_condition(group, item, names, values) for group in or_groups)
    parts = [p.strip() for p in re.split(r"\s+AND\s+", expr.strip(), flags=re.IGNORECASE)]
    for clause in parts:
        if clause.lower().startswith("attribute_not_exists(") and clause.endswith(")"):
            attr = _resolve_name(clause[len("attribute_not_exists(") : -1], names)
            if item is not None and attr in item:
                return False
            continue
        if clause.lower().startswith("attribute_exists(") and clause.endswith(")"):
            attr = _resolve_name(clause[len("attribute_exists(") : -1], names)
            if item is None or attr not in item:
                return False
            continue

        matched = False
        for op in (">=", "<=", "=", ">", "<"):
            if op in clause:
                lhs, rhs = clause.split(op, 1)
                attr = _resolve_name(lhs, names)
                target = _resolve_val(rhs, values)
                if item is None or attr not in item:
                    return False
                actual = item[attr]
                if op == "=" and actual != target:
                    return False
                if op == ">" and not (actual > target):
                    return False
                if op == "<" and not (actual < target):
                    return False
                if op == ">=" and not (actual >= target):
                    return False
                if op == "<=" and not (actual <= target):
                    return False
                matched = True
                break
        if not matched:
            raise NotImplementedError(f"Unsupported ConditionExpression clause: {clause}")
    return True


def _apply_update_expression(
    existing: dict[str, Any] | None,
    key: dict[str, Any],
    expr: str,
    names: dict[str, str] | None = None,
    values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target = copy.deepcopy(existing) if existing is not None else copy.deepcopy(key)

    # Split into SET / ADD / REMOVE sections preserving order
    sections = re.split(r"\b(SET|ADD|REMOVE)\b", expr.strip())
    idx = 1
    while idx < len(sections):
        kw = sections[idx].upper()
        body = sections[idx + 1].strip() if idx + 1 < len(sections) else ""
        idx += 2
        if not body:
            continue
        if kw == "SET":
            for assign in body.split(","):
                assign = assign.strip()
                if not assign:
                    continue
                lhs, rhs = assign.split("=", 1)
                attr = _resolve_name(lhs, names)
                val = _resolve_val(rhs, values)
                if val is not None:
                    target[attr] = copy.deepcopy(val)
        elif kw == "ADD":
            for add_clause in body.split(","):
                add_clause = add_clause.strip()
                if not add_clause:
                    continue
                parts = add_clause.split()
                attr = _resolve_name(parts[0], names)
                delta = _resolve_val(parts[1], values)
                cur = target.get(attr, 0)
                target[attr] = cur + delta
        elif kw == "REMOVE":
            for rem in body.split(","):
                attr = _resolve_name(rem, names)
                target.pop(attr, None)
    return target


def _eval_boto_condition(cond: ConditionBase, item: dict[str, Any]) -> bool:
    if isinstance(cond, And):
        return all(_eval_boto_condition(child, item) for child in cond._values)
    if isinstance(cond, Equals):
        attr, val = cond._values
        return item.get(attr.name) == val
    if isinstance(cond, BeginsWith):
        attr, prefix = cond._values
        v = item.get(attr.name)
        return isinstance(v, str) and v.startswith(prefix)
    if isinstance(cond, Between):
        attr, low, high = cond._values
        v = item.get(attr.name)
        return v is not None and low <= v <= high
    if isinstance(cond, GreaterThanEquals):
        attr, low = cond._values
        v = item.get(attr.name)
        return v is not None and v >= low
    if isinstance(cond, LessThanEquals):
        attr, high = cond._values
        v = item.get(attr.name)
        return v is not None and v <= high
    # Handle AttributeNotEquals if Attr().ne is used
    op_name = getattr(cond, "expression_operator", "")
    if op_name == "<>":
        attr, val = cond._values
        return item.get(attr.name) != val
    raise NotImplementedError(f"Unsupported boto3 condition: {type(cond)} ({op_name})")


def _make_client_error(code: str, message: str, *, reasons: list[dict[str, Any]] | None = None) -> ClientError:
    payload: dict[str, Any] = {"Error": {"Code": code, "Message": message}}
    if reasons is not None:
        payload["CancellationReasons"] = reasons
    return ClientError(payload, "DynamoDbMock")


class InMemoryDynamoStore:
    """Thread-safe in-memory storage backing all 9 TeamPulse DynamoDB tables and GSIs."""

    def __init__(self, *, table_prefix: str = "teampulse_") -> None:
        self.table_prefix = table_prefix
        self.lock = threading.RLock()
        self.tables: dict[str, dict[tuple[str, str], dict[str, Any]]] = {
            name: {} for name in _TABLE_GSIS
        }
        self.default_query_page_size: int | None = None
        self.inject_unprocessed_keys_once: int = 0
        self.inject_error_on_table: dict[str, Exception] = {}

    def _canonical_name(self, table_name: str) -> str:
        if table_name in self.tables:
            return table_name
        # Normalize arbitrary test prefixes onto canonical definitions
        for suffix in (
            "users",
            "teams",
            "players",
            "matches",
            "performances",
            "training_sessions",
            "schedules",
            "ai_conversations",
            "training_plans",
        ):
            if table_name.endswith(suffix):
                return f"teampulse_{suffix}"
        if table_name not in self.tables:
            self.tables[table_name] = {}
        return table_name

    def _maybe_raise_injected(self, table_name: str) -> None:
        canon = self._canonical_name(table_name)
        err = self.inject_error_on_table.get(table_name) or self.inject_error_on_table.get(canon)
        if err is not None:
            raise err


class InMemoryDynamoTable:
    """Boto3-compatible `Table` mock operating against `InMemoryDynamoStore`."""

    def __init__(self, store: InMemoryDynamoStore, table_name: str) -> None:
        self._store = store
        self.name = table_name
        self._canon = store._canonical_name(table_name)

    def _bucket(self) -> dict[tuple[str, str], dict[str, Any]]:
        return self._store.tables[self._canon]

    def put_item(
        self,
        *,
        Item: dict[str, Any],
        ConditionExpression: str | None = None,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._store._maybe_raise_injected(self.name)
        with self._store.lock:
            key_tuple = (str(Item["pk"]), str(Item["sk"]))
            existing = self._bucket().get(key_tuple)
            if not _eval_condition(
                ConditionExpression, existing, ExpressionAttributeNames, ExpressionAttributeValues
            ):
                raise _make_client_error("ConditionalCheckFailedException", "The conditional request failed")
            stored = copy.deepcopy(to_dynamo_value(Item))
            self._bucket()[key_tuple] = stored
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def get_item(
        self,
        *,
        Key: dict[str, Any],
        ConsistentRead: bool = False,
    ) -> dict[str, Any]:
        self._store._maybe_raise_injected(self.name)
        with self._store.lock:
            key_tuple = (str(Key["pk"]), str(Key["sk"]))
            item = self._bucket().get(key_tuple)
            if item is None:
                return {}
            return {"Item": copy.deepcopy(item)}

    def update_item(
        self,
        *,
        Key: dict[str, Any],
        UpdateExpression: str,
        ConditionExpression: str | None = None,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
        ReturnValues: str = "NONE",
    ) -> dict[str, Any]:
        self._store._maybe_raise_injected(self.name)
        with self._store.lock:
            key_tuple = (str(Key["pk"]), str(Key["sk"]))
            existing = self._bucket().get(key_tuple)
            if not _eval_condition(
                ConditionExpression, existing, ExpressionAttributeNames, ExpressionAttributeValues
            ):
                raise _make_client_error("ConditionalCheckFailedException", "The conditional request failed")
            norm_vals = (
                {k: to_dynamo_value(v) for k, v in ExpressionAttributeValues.items()}
                if ExpressionAttributeValues
                else None
            )
            updated = _apply_update_expression(
                existing, Key, UpdateExpression, ExpressionAttributeNames, norm_vals
            )
            self._bucket()[key_tuple] = updated
            out: dict[str, Any] = {"ResponseMetadata": {"HTTPStatusCode": 200}}
            if ReturnValues == "ALL_NEW":
                out["Attributes"] = copy.deepcopy(updated)
            return out

    def delete_item(
        self,
        *,
        Key: dict[str, Any],
        ConditionExpression: str | None = None,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._store._maybe_raise_injected(self.name)
        with self._store.lock:
            key_tuple = (str(Key["pk"]), str(Key["sk"]))
            existing = self._bucket().get(key_tuple)
            if not _eval_condition(
                ConditionExpression, existing, ExpressionAttributeNames, ExpressionAttributeValues
            ):
                raise _make_client_error("ConditionalCheckFailedException", "The conditional request failed")
            self._bucket().pop(key_tuple, None)
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def query(
        self,
        *,
        KeyConditionExpression: ConditionBase,
        IndexName: str | None = None,
        FilterExpression: ConditionBase | None = None,
        ScanIndexForward: bool = True,
        Limit: int | None = None,
        ExclusiveStartKey: dict[str, Any] | None = None,
        ConsistentRead: bool = False,
    ) -> dict[str, Any]:
        self._store._maybe_raise_injected(self.name)
        with self._store.lock:
            all_items = list(self._bucket().values())
            if IndexName:
                gsi_def = _TABLE_GSIS[self._canon][IndexName]
                pk_attr, sk_attr, projection = gsi_def
                # Sparse GSI: item only appears if PK (and SK when defined) are present!
                candidates = [
                    it
                    for it in all_items
                    if pk_attr in it and (sk_attr is None or sk_attr in it)
                ]
            else:
                pk_attr, sk_attr, projection = "pk", "sk", "ALL"
                candidates = all_items

            matched = [it for it in candidates if _eval_boto_condition(KeyConditionExpression, it)]

            def _sort_key(it: dict[str, Any]) -> tuple[Any, ...]:
                if sk_attr:
                    return (str(it[pk_attr]), it[sk_attr], str(it["pk"]), str(it["sk"]))
                return (str(it[pk_attr]), str(it["pk"]), str(it["sk"]))

            matched.sort(key=_sort_key, reverse=not ScanIndexForward)

            if FilterExpression is not None:
                matched = [it for it in matched if _eval_boto_condition(FilterExpression, it)]

            start_idx = 0
            if ExclusiveStartKey is not None:
                start_idx = int(ExclusiveStartKey.get("_offset", 0))

            page_cap = self._store.default_query_page_size
            effective_limit = Limit
            if page_cap is not None:
                effective_limit = (
                    min(Limit, page_cap) if Limit is not None else page_cap
                )

            if effective_limit is not None:
                page = matched[start_idx : start_idx + effective_limit]
                next_idx = start_idx + len(page)
                last_key = (
                    {"_offset": next_idx} if next_idx < len(matched) and len(page) > 0 else None
                )
            else:
                page = matched[start_idx:]
                last_key = None

            out_items: list[dict[str, Any]] = []
            for it in page:
                if projection == "KEYS_ONLY":
                    proj_item = {"pk": it["pk"], "sk": it["sk"]}
                    if pk_attr not in proj_item and pk_attr in it:
                        proj_item[pk_attr] = it[pk_attr]
                    if sk_attr and sk_attr not in proj_item and sk_attr in it:
                        proj_item[sk_attr] = it[sk_attr]
                    out_items.append(copy.deepcopy(proj_item))
                else:
                    out_items.append(copy.deepcopy(it))

            resp: dict[str, Any] = {"Items": out_items, "Count": len(out_items)}
            if last_key is not None:
                resp["LastEvaluatedKey"] = last_key
            return resp


class InMemoryDynamoResource:
    """Mock `boto3.resource('dynamodb')` supporting `Table(...)` and `batch_get_item(...)`."""

    def __init__(self, store: InMemoryDynamoStore) -> None:
        self._store = store

    def Table(self, table_name: str) -> InMemoryDynamoTable:
        return InMemoryDynamoTable(self._store, table_name)

    def batch_get_item(self, *, RequestItems: dict[str, Any]) -> dict[str, Any]:
        responses: dict[str, list[dict[str, Any]]] = {}
        unprocessed: dict[str, Any] = {}
        with self._store.lock:
            for table_name, req in RequestItems.items():
                self._store._maybe_raise_injected(table_name)
                tbl = InMemoryDynamoTable(self._store, table_name)
                keys = list(req.get("Keys", []))
                if self._store.inject_unprocessed_keys_once > 0 and len(keys) > 1:
                    split_at = max(1, len(keys) - self._store.inject_unprocessed_keys_once)
                    self._store.inject_unprocessed_keys_once = 0
                    process_now, defer = keys[:split_at], keys[split_at:]
                    unprocessed[table_name] = {
                        "Keys": defer,
                        "ConsistentRead": req.get("ConsistentRead", False),
                    }
                else:
                    process_now = keys

                rows: list[dict[str, Any]] = []
                for k in process_now:
                    got = tbl.get_item(Key=k, ConsistentRead=req.get("ConsistentRead", False))
                    if "Item" in got:
                        rows.append(got["Item"])
                responses[table_name] = rows
        out: dict[str, Any] = {"Responses": responses}
        if unprocessed:
            out["UnprocessedKeys"] = unprocessed
        return out


class InMemoryDynamoClient:
    """Mock low-level `boto3.client('dynamodb')` implementing wire `transact_write_items`."""

    def __init__(self, store: InMemoryDynamoStore) -> None:
        self._store = store
        self._deserializer = TypeDeserializer()

    def _from_wire_map(self, raw_map: dict[str, Any] | None) -> dict[str, Any] | None:
        if raw_map is None:
            return None
        return {k: self._deserializer.deserialize(v) for k, v in raw_map.items()}

    def describe_table(self, *, TableName: str) -> dict[str, Any]:
        canon = self._store._canonical_name(TableName)
        gsis = [
            {"IndexName": idx_name, "IndexStatus": "ACTIVE"}
            for idx_name in _TABLE_GSIS.get(canon, {})
        ]
        return {
            "Table": {
                "TableName": TableName,
                "TableStatus": "ACTIVE",
                "GlobalSecondaryIndexes": gsis,
            }
        }

    def transact_write_items(self, *, TransactItems: list[dict[str, Any]]) -> dict[str, Any]:
        if len(TransactItems) > 100:
            raise _make_client_error("ValidationException", "Too many items in transaction")

        with self._store.lock:
            # 1. Pre-check all conditions atomically against current state
            reasons: list[dict[str, Any]] = []
            any_failed = False
            seen_keys: set[tuple[str, str, str]] = set()

            for entry in TransactItems:
                op_name = next(iter(entry))
                spec = entry[op_name]
                tname = spec["TableName"]
                self._store._maybe_raise_injected(tname)
                canon = self._store._canonical_name(tname)
                bucket = self._store.tables[canon]

                if op_name == "Put":
                    item = self._from_wire_map(spec["Item"]) or {}
                    k_tuple = (str(item["pk"]), str(item["sk"]))
                else:
                    key = self._from_wire_map(spec["Key"]) or {}
                    k_tuple = (str(key["pk"]), str(key["sk"]))

                uniq = (canon, k_tuple[0], k_tuple[1])
                if uniq in seen_keys:
                    raise _make_client_error(
                        "ValidationException",
                        "Transaction request cannot include multiple operations on one item",
                    )
                seen_keys.add(uniq)

                existing = bucket.get(k_tuple)
                cond = spec.get("ConditionExpression")
                names = spec.get("ExpressionAttributeNames")
                vals = self._from_wire_map(spec.get("ExpressionAttributeValues"))
                if not _eval_condition(cond, existing, names, vals):
                    reasons.append({"Code": "ConditionalCheckFailed", "Message": "The conditional request failed"})
                    any_failed = True
                else:
                    reasons.append({"Code": "None"})

            if any_failed:
                raise _make_client_error(
                    "TransactionCanceledException",
                    "Transaction cancelled, please refer cancellation reasons for specific reasons",
                    reasons=reasons,
                )

            # 2. Apply mutations atomically (already holding store lock)
            for entry in TransactItems:
                op_name = next(iter(entry))
                spec = entry[op_name]
                if op_name == "ConditionCheck":
                    continue
                canon = self._store._canonical_name(spec["TableName"])
                bucket = self._store.tables[canon]
                names = spec.get("ExpressionAttributeNames")
                vals = self._from_wire_map(spec.get("ExpressionAttributeValues"))

                if op_name == "Put":
                    item = self._from_wire_map(spec["Item"]) or {}
                    bucket[(str(item["pk"]), str(item["sk"]))] = item
                elif op_name == "Update":
                    key = self._from_wire_map(spec["Key"]) or {}
                    kt = (str(key["pk"]), str(key["sk"]))
                    bucket[kt] = _apply_update_expression(
                        bucket.get(kt), key, spec["UpdateExpression"], names, vals
                    )
                elif op_name == "Delete":
                    key = self._from_wire_map(spec["Key"]) or {}
                    bucket.pop((str(key["pk"]), str(key["sk"])), None)

            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def close(self) -> None:
        return None


class InMemoryDynamoManager(DynamoDbClientManager):
    """Drop-in `DynamoDbClientManager` backed by `InMemoryDynamoStore` for unit & contract tests."""

    def __init__(self, store: InMemoryDynamoStore | None = None, *, table_prefix: str = "teampulse_") -> None:
        self.region = "ap-southeast-2"
        self.table_prefix = table_prefix
        self.aws_profile = None
        self.endpoint_url = "http://in-memory-mock"
        self.store = store or InMemoryDynamoStore(table_prefix=table_prefix)
        self._client = InMemoryDynamoClient(self.store)
        self._resource = InMemoryDynamoResource(self.store)
        self._sts_client = None

    def verify_connectivity(
        self, *, expected_account_suffix: str | None = None, check_all_tables: bool = True
    ) -> DynamoConnectivityStatus:
        return DynamoConnectivityStatus(
            account_suffix="9275",
            region=self.region,
            profile_mode="in_memory_mock",
            endpoint_url=self.endpoint_url,
            verified_tables=[self.table_name(s) for s in _TABLE_GSIS],
            all_active=True,
        )

    def close(self) -> None:
        return None
