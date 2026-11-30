"""`data_asset_manifest.yaml` 的契约模型。

一个数据资产 = 一份只读的原始文件 + 它从哪来 + 用哪些 parser 版本解析出了什么。
manifest 是数据智能层唯一的账本：原始文件靠内容哈希在原始库里寻址，
解析结果靠 ``(parser, config_hash)`` 寻址，科学解释再靠 manifest 回到原始字节。

通用性约束：

- parser 以数据格式为键（``spectrum.csv@1.0.0``），仪器只是元数据；
- 所有字段对其他仓库是黑盒字符串或标准类型，不出现仪器专用的顶层字段；
- 时间一律带时区；哈希一律 ``sha256:<64 hex>``。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from .base import ContractModel, NonEmptyStr
from .revision import is_revision

DATA_ASSET_SCHEMA_VERSION = 1
QcStatus = Literal["pass", "warn", "fail"]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AssetId = Annotated[str, Field(pattern=r"^asset_[A-Za-z0-9_-]{8,64}$")]
ParserKey = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*@[0-9]+\.[0-9]+\.[0-9]+$")]


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return value


class RawObjectRef(ContractModel):
    """原始文件在内容寻址原始库中的位置。"""

    # 相对工作区：data_assets/sha256/<ab>/<digest>
    path: NonEmptyStr
    sha256: Sha256Hex
    bytes: int = Field(ge=0)
    original_name: NonEmptyStr
    acquired_at: datetime

    @field_validator("acquired_at")
    @classmethod
    def _acquired_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @model_validator(mode="after")
    def _path_matches_digest(self) -> "RawObjectRef":
        """路径必须以自己的摘要结尾，否则账本与原始库对不上。"""

        normalized = self.path.replace("\\", "/")
        parts = [part for part in normalized.split("/") if part not in {"", "."}]
        if len(parts) != 4 or ".." in parts or normalized.startswith("/"):
            raise ValueError(f"raw.path must be a safe relative path: {self.path!r}")
        if (
            parts[0] != "data_assets"
            or parts[1] != "sha256"
            or parts[2] != self.sha256[:2]
            or parts[3] != self.sha256
        ):
            raise ValueError(
                "raw.path must be data_assets/sha256/<ab>/<{sha256}>, "
                f"got {self.path!r}"
            )
        return self


class DataAssetSource(ContractModel):
    """原始文件入库前的位置与运行上下文。"""

    path: NonEmptyStr
    run_session_id: str | None = None
    relative_path: str | None = None
    workflow_id: str | None = None
    experiment_id: str | None = None
    # 以下三项只对数据采集监听器自动入库的资产有值
    collector_id: str | None = None
    watcher_name: str | None = None
    # SmartDataHub 数据分类（result_data / sample_record / report / device_log / other）
    data_type: str | None = None


class QcSummary(ContractModel):
    """一次解析的 QC 结论摘要；明细在 ``qc.json``。"""

    status: QcStatus
    warnings: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)


class DerivedRef(ContractModel):
    """一个 parser 版本对某资产产出的一次解析结果。"""

    parser: ParserKey
    config_hash: str
    output_hash: str
    # 不叫 schema：会遮蔽 pydantic BaseModel.schema；与 capability 的 DataProduct.schema_ref 同名。
    schema_ref: NonEmptyStr
    qc: QcSummary
    # 相对工作区：data_assets/derived/<asset_id>/<parser>/<version>/<config_hash>/output.json
    output_path: NonEmptyStr
    parsed_at: datetime

    @field_validator("config_hash", "output_hash")
    @classmethod
    def _hash_shape(cls, value: str) -> str:
        if not is_revision(value):
            raise ValueError(f"expected sha256:<64 hex>, got {value!r}")
        return value

    @field_validator("parsed_at")
    @classmethod
    def _parsed_aware(cls, value: datetime) -> datetime:
        return _aware(value)


class DataAssetManifest(ContractModel):
    """数据资产清单顶层契约。"""

    schema_version: int = Field(default=DATA_ASSET_SCHEMA_VERSION, ge=1)
    asset_id: AssetId
    instrument_id: NonEmptyStr
    sample_id: str | None = None
    experiment_id: str | None = None
    run_session_id: str | None = None
    # 对应 instrument_capability.yaml 里 data_products[].id；没有匹配时为空。
    data_product: str | None = None
    # 文件格式标签（扩展名小写，如 csv / txt / spc）；parser 以它为键选择。
    format: NonEmptyStr
    raw: RawObjectRef
    source: DataAssetSource | None = None
    ingested_at: datetime
    derived: list[DerivedRef] = Field(default_factory=list)

    @field_validator("ingested_at")
    @classmethod
    def _ingested_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @model_validator(mode="after")
    def _derived_unique(self) -> "DataAssetManifest":
        """同一 (parser, config_hash) 只允许一条解析记录。"""

        seen: set[tuple[str, str]] = set()
        for item in self.derived:
            key = (item.parser, item.config_hash)
            if key in seen:
                raise ValueError(f"duplicate derived entry for {item.parser} / {item.config_hash}")
            seen.add(key)
        return self

    def find_derived(self, parser_key: str, config_hash: str) -> DerivedRef | None:
        """按 ``(parser, config_hash)`` 找已有解析记录。"""

        for item in self.derived:
            if item.parser == parser_key and item.config_hash == config_hash:
                return item
        return None

    def worst_qc(self) -> str | None:
        """返回全部解析记录里最差的 QC 状态；没有解析过时为 None。"""

        order = {"fail": 2, "warn": 1, "pass": 0}
        if not self.derived:
            return None
        return max((item.qc.status for item in self.derived), key=lambda status: order[status])


def manifest_to_public_dict(manifest: DataAssetManifest) -> dict[str, Any]:
    """返回给 MCP / CLI 用的 manifest 投影（JSON 安全）。"""

    return manifest.model_dump(mode="json", exclude_none=True)
