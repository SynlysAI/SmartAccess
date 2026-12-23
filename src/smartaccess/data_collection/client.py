"""SmartDataHub 数据入库 HTTP 客户端。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, BinaryIO, Iterator
from uuid import uuid4

import requests
from urllib3.fields import RequestField

from .config import ServerConfig
from .models import UploadQueueItem

# __iter__ 每次迭代取出的块大小；实际发送由 urllib3 按自己的块大小调用 read。
_ITER_BLOCK_SIZE = 64 * 1024


class _MultipartStream:
    """multipart 请求体的流式封装：头部字节 + 文件内容 + 结尾字节。

    内存里只保留头部和结尾两小段，文件内容按需从文件对象里读。
    requests 看到这种对象不会把内容读进内存，而是交给 urllib3 边读边发；
    __len__ 让 requests 能算出 Content-Length，因此不会退化成 chunked 传输。
    """

    def __init__(
        self,
        prefix: bytes,
        file_object: BinaryIO,
        file_size: int,
        suffix: bytes,
    ) -> None:
        """初始化流式请求体。

        Args:
            prefix: 文件内容之前的字节（metadata 字段 + 文件字段的头）。
            file_object: 以二进制只读方式打开的待上传文件对象。
            file_size: 待上传文件的字节数。
            suffix: 文件内容之后的字节（结尾边界）。
        """

        self._prefix = prefix
        self._file_object = file_object
        self._file_size = file_size
        self._suffix = suffix
        self._total_size = len(prefix) + file_size + len(suffix)
        self._position = 0
        # 文件对象当前的偏移量；与需要的位置不一致时才 seek。
        self._file_offset = 0

    def __len__(self) -> int:
        """返回整个请求体的字节数，供 requests 填写 Content-Length。

        Returns:
            请求体总字节数。
        """

        return self._total_size

    def __iter__(self) -> Iterator[bytes]:
        """从当前位置起按块迭代剩余内容。

        requests 靠 __iter__ 判断「这是流式请求体」并记录起始位置以便重定向时回卷；
        实际发送走的是 read()，这里只是保持文件对象的常规语义。

        Yields:
            请求体的若干字节块，读到结尾为止。
        """

        while True:
            block = self.read(_ITER_BLOCK_SIZE)
            if not block:
                return
            yield block

    def read(self, size: int = -1) -> bytes:
        """从当前位置读出最多 size 字节。

        Args:
            size: 要读出的字节数；小于 0 表示读出剩余全部内容。

        Returns:
            读到的字节；已经读到结尾时返回空 bytes。
        """

        if size is None or size < 0:
            size = self._total_size - self._position
        if size <= 0:
            return b""
        size = min(size, self._total_size - self._position)
        if size <= 0:
            return b""

        chunks: list[bytes] = []
        prefix_size = len(self._prefix)
        file_end = prefix_size + self._file_size

        # 1）头部字节
        if self._position < prefix_size:
            end = min(self._position + size, prefix_size)
            chunks.append(self._prefix[self._position : end])
            size -= end - self._position
            self._position = end

        # 2）文件内容
        if size > 0 and self._position < file_end:
            file_offset = max(self._position - prefix_size, 0)
            if self._file_offset != file_offset:
                self._file_object.seek(file_offset)
                self._file_offset = file_offset
            wanted = min(size, file_end - self._position)
            data = self._file_object.read(wanted)
            chunks.append(data)
            self._position += len(data)
            self._file_offset += len(data)
            size -= len(data)

        # 3）结尾字节
        if size > 0 and self._position >= file_end:
            offset = self._position - file_end
            data = self._suffix[offset : offset + size]
            chunks.append(data)
            self._position += len(data)

        return b"".join(chunks)

    def tell(self) -> int:
        """返回当前读取位置。

        Returns:
            已经读出的字节数。
        """

        return self._position

    def seek(self, offset: int, whence: int = 0) -> int:
        """移动读取位置，语义与文件对象的 seek 一致。

        Args:
            offset: 偏移量。
            whence: 起点，0 表示开头，1 表示当前位置，2 表示结尾。

        Returns:
            移动后的读取位置。
        """

        if whence == 0:
            target = offset
        elif whence == 1:
            target = self._position + offset
        elif whence == 2:
            target = self._total_size + offset
        else:
            raise ValueError(f"invalid whence ({whence}, should be 0, 1 or 2)")
        if target < 0:
            raise ValueError(f"negative seek position {target}")
        self._position = target
        return self._position


def _build_multipart_stream(
    metadata: dict[str, Any],
    filename: str,
    content_type: str,
    file_object: BinaryIO,
) -> tuple[_MultipartStream, str]:
    """按 requests/urllib3 的格式拼出 multipart 请求体，文件内容保持流式。

    生成的字节与 requests 用 files= 生成的完全一致（字段顺序、边界、各部分的头），
    区别只在于文件内容不读进内存。

    Args:
        metadata: 随文件一起提交的元数据。
        filename: 文件名，可以是中文等非 ASCII 字符。
        content_type: 文件部分的 Content-Type。
        file_object: 以二进制只读方式打开的待上传文件对象。

    Returns:
        (流式请求体, 请求头 Content-Type 的值)。
    """

    boundary = uuid4().hex
    metadata_bytes = json.dumps(metadata, ensure_ascii=False).encode("utf-8")

    # 字段顺序与 requests 一致：先普通字段 metadata，再文件字段 file。
    # 头部直接用 urllib3 的 RequestField 渲染，中文文件名等细节与 requests 完全相同。
    metadata_field = RequestField.from_tuples("metadata", metadata_bytes)
    file_field = RequestField(name="file", data=b"", filename=filename)
    file_field.make_multipart(content_type=content_type)

    prefix = b"".join(
        [
            f"--{boundary}\r\n".encode("latin-1"),
            metadata_field.render_headers().encode("utf-8"),
            metadata_bytes,
            b"\r\n",
            f"--{boundary}\r\n".encode("latin-1"),
            file_field.render_headers().encode("utf-8"),
        ]
    )
    suffix = b"\r\n" + f"--{boundary}--\r\n".encode("latin-1")

    file_object.seek(0, 2)
    file_size = file_object.tell()
    file_object.seek(0)

    return _MultipartStream(prefix, file_object, file_size, suffix), (
        f"multipart/form-data; boundary={boundary}"
    )


class DataHubClient:
    """将本地采集文件上传到 SmartDataHub 中心服务。"""

    def __init__(
        self,
        config: ServerConfig,
        *,
        api_token_provider: Callable[[], str] | None = None,
        reauthenticate: Callable[[str | None], str | None] | None = None,
    ) -> None:
        """初始化中心服务客户端。

        Args:
            config: 中心服务连接配置。
            api_token_provider: 每次上传时取最新令牌的回调；为空时沿用配置里的令牌。
            reauthenticate: 上传遇到 401 时换取新令牌的回调；为空时不重试。
        """

        self._config = config
        self._session = requests.Session()
        self._api_token_provider = api_token_provider
        self._reauthenticate = reauthenticate

    def _current_token(self) -> str:
        """取本次上传要用的令牌。

        Returns:
            provider 取到的最新令牌；provider 为空或没取到令牌时返回配置里的令牌。
        """

        if self._api_token_provider is not None:
            token = str(self._api_token_provider() or "").strip()
            if token:
                return token
        return self._config.api_token.strip()

    def upload_file(self, item: UploadQueueItem) -> dict[str, Any]:
        """上传单个队列文件，并返回中心服务响应。

        每次上传都现取最新令牌；遇到 401 时换取新令牌并重试一次，重试仍失败按原有
        失败语义抛出（由上传工作器记一次失败并按最大重试次数决定是否终止）。

        Args:
            item: 待上传文件队列条目。

        Returns:
            中心服务返回的 JSON 数据。
        """

        token = self._current_token()
        try:
            response = self._post(item, token)
        except requests.HTTPError as exc:
            if (
                self._reauthenticate is None
                or exc.response is None
                or exc.response.status_code != 401
            ):
                raise
            refreshed = self._reauthenticate(token)
            if not refreshed:
                raise
            response = self._post(item, refreshed)
        return response.json() if response.content else {}

    def _post(self, item: UploadQueueItem, token: str) -> requests.Response:
        """用指定令牌把队列文件流式上传到中心服务。

        Args:
            item: 待上传文件队列条目。
            token: 本次上传使用的令牌。

        Returns:
            中心服务的响应对象（已校验状态码）。

        Raises:
            requests.HTTPError: 中心服务返回了非 2xx 状态码。
        """

        endpoint = f"{self._config.base_url}/api/data/ingest/files"
        with item.file_path.open("rb") as file_object:
            body, content_type = _build_multipart_stream(
                self._build_metadata(item),
                item.filename,
                item.content_type,
                file_object,
            )
            # data 传可读对象：requests 不把请求体读进内存，urllib3 按块边读边发。
            response = self._session.post(
                endpoint,
                data=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": content_type,
                },
                timeout=self._config.timeout_seconds,
            )
        response.raise_for_status()
        return response

    @staticmethod
    def _build_metadata(item: UploadQueueItem) -> dict[str, Any]:
        """构建与 SmartDataHub 兼容的上传元数据。

        Args:
            item: 待上传文件队列条目。

        Returns:
            请求中提交的文件元数据。
        """

        metadata = {
            "collector_id": item.collector_id,
            "device_id": item.device_id,
            "watcher_name": item.watcher_name,
            "watcher_type": item.watcher_type,
            "source_type": "collector",
            "data_type": item.data_type,
            "asset_kind": item.asset_kind,
            "asset_group_id": item.asset_group_id,
            "root_name": item.root_name,
            "relative_path": item.relative_path,
            "filename": item.filename,
            "content_type": item.content_type,
            "file_size": item.file_size,
            "file_hash": item.file_hash,
            "created_at": item.created_at.isoformat(),
            "metadata": item.metadata,
        }
        # 采集时打标的平台任务 ID提升到顶层，SpecLabOS 会据此自动绑定运行记录
        device_run_id = str((item.metadata or {}).get("device_run_id") or "")
        if device_run_id:
            metadata["device_run_id"] = device_run_id
        # 采集时的登录用户提升到顶层，SpecLabOS 会把它存为数据资产的操作人
        operator = str((item.metadata or {}).get("operator") or "").strip()
        if operator:
            metadata["operator"] = operator
        return metadata
