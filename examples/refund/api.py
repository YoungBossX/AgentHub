"""One in-memory ledger per demo instance. Roles are simulated, not authentication."""
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["support", "review"]
    action: Literal["apply", "approve", "reject"]
    key: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=0)
    cents: int | None = Field(default=None, gt=0)
    reason: Literal["商品破损", "退差价", "取消订单", "退还运费"] | None = None


def create_app():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lock = Lock()
    orders = {
        "AH-1048": ("无线降噪耳机", 69900),
        "AH-1047": ("机械键盘", 45900),
        "AH-1046": ("便携蓝牙音箱", 32900),
        "AH-1045": ("桌面阅读灯", 18900),
    }
    history = {order: [] for order in orders}
    history["AH-1047"].append(dict(id="RF-1047-01", cents=5900, reason="退差价", status="pending"))
    history["AH-1046"].append(dict(id="RF-1046-01", cents=3000, reason="退还运费", status="approved"))
    history["AH-1045"].append(dict(id="RF-1045-01", cents=18900, reason="取消订单", status="approved"))
    seen = {}

    def snapshot(order):
        product, paid = orders[order]
        records = history[order]
        returned = sum(r["cents"] for r in records if r["status"] == "approved")
        version = sum(1 if r["status"] == "pending" else 2 for r in records)
        return dict(id=order, product=product, paid=paid, refunded=returned, remaining=paid - returned,
                    version=version, records=list(reversed(records)))

    @app.get("/api/orders")
    def list_orders():
        with lock:
            return [snapshot(order) for order in orders]

    @app.post("/api/orders/{order}/refunds")
    def change(order: str, data: Action):
        if order not in orders:
            raise HTTPException(404, "订单不存在")
        if (data.role == "support") != (data.action == "apply"):
            raise HTTPException(403, "当前角色无权执行此操作")
        with lock:
            key = (order, data.key)
            if key in seen:
                if seen[key] != data:
                    raise HTTPException(409, "请求编号已用于其他操作")
                return snapshot(order)
            current = snapshot(order)
            if current["version"] != data.version:
                raise HTTPException(409, "订单已更新，请刷新后重试")
            records = history[order]
            pending = bool(records and records[-1]["status"] == "pending")
            if data.action == "apply":
                if pending:
                    raise HTTPException(409, "已有待审核退款，请勿重复申请")
                if not data.reason or not data.cents or data.cents > current["remaining"]:
                    raise HTTPException(422, "请核对退款原因及可退金额")
                ref = f"RF-{order[3:]}-{len(records) + 1:02d}"
                records.append(dict(id=ref, cents=data.cents, reason=data.reason, status="pending"))
            else:
                if data.cents is not None or data.reason is not None:
                    raise HTTPException(422, "审核不能修改申请")
                if not pending:
                    raise HTTPException(409, "没有待审核的退款")
                # Replace records so an earlier response cannot change during serialization.
                status = "approved" if data.action == "approve" else "rejected"
                records[-1] = {**records[-1], "status": status}
            seen[key] = data
            return snapshot(order)

    return app
