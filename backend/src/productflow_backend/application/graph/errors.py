"""图引擎的错误类型。

对应 Go ``internal/platform/apperr``：Catalog 与 ChangeSet 的失败都是面向用户的
Validation（HTTP 400），冲突类是 409。``BusinessValidationError`` 已经是后端
统一的 400 错误，这里只做语义化子类，不改既有错误层级。
"""

from __future__ import annotations

from productflow_backend.domain.errors import BusinessError, BusinessValidationError


class GraphValidationError(BusinessValidationError):
    """图目录或图命令的校验失败（未登记 key、退役 plan key、取值越界等）。"""


class GraphConflictError(BusinessError):
    """图状态不允许当前写入：revision 不匹配、已有 running、已有 inverse 等。"""

    status_code = 409


class GraphNotFoundError(BusinessError):
    """图、节点、run 或提案不存在。"""

    status_code = 404
