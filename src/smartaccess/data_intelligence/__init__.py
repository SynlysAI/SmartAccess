"""数据智能层：原始库、资产清单、版本化 parser、QC 与解析服务。"""

from .collector_sink import CollectionAssetIngester
from .parser_registry import ParserError, ParserRegistry, ParserSpec
from .parsers import ParseError
from .manifest import ManifestStore, new_asset_id, run_artifact_asset_id
from .qc import QcReport, run_qc
from .raw_store import RawObject, RawStore, RawStoreError, RawVerification
from .service import DataIntelligenceService, IngestResult, ParseResult, ReparseReport

__all__ = [
    "CollectionAssetIngester",
    "DataIntelligenceService",
    "IngestResult",
    "ManifestStore",
    "ParseError",
    "ParseResult",
    "ParserError",
    "ParserRegistry",
    "ParserSpec",
    "QcReport",
    "RawObject",
    "RawStore",
    "RawStoreError",
    "RawVerification",
    "ReparseReport",
    "new_asset_id",
    "run_artifact_asset_id",
    "run_qc",
]
