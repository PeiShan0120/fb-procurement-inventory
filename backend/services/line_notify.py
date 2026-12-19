import base64
import hashlib
import hmac

import httpx
import structlog

from config import settings

log = structlog.get_logger()

_LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"
_LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


def verify_signature(body: bytes, signature: str) -> bool:
    """Verify X-Line-Signature using HMAC-SHA256."""
    if not settings.LINE_CHANNEL_SECRET:
        return False
    mac = hmac.new(settings.LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256)
    expected = base64.b64encode(mac.digest()).decode("ascii")
    return hmac.compare_digest(expected, signature)


def _auth_headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }


async def reply_text(reply_token: str, text: str) -> bool:
    """Send a reply message to the LINE user who triggered the event."""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not reply_token:
        return False
    payload = {
        "replyToken": reply_token,
        "messages": [{"type": "text", "text": text}],
    }
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(_LINE_REPLY_URL, json=payload, headers=_auth_headers(), timeout=5)
        return r.status_code == 200
    except Exception as e:
        log.error("line_reply_error", error=str(e))
        return False


async def reply_flex(reply_token: str, alt_text: str, flex_content: dict) -> bool:
    """Send a Flex Message reply to LINE."""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not reply_token:
        return False
    payload = {
        "replyToken": reply_token,
        "messages": [{"type": "flex", "altText": alt_text, "contents": flex_content}],
    }
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(_LINE_REPLY_URL, json=payload, headers=_auth_headers(), timeout=5)
        if r.status_code != 200:
            log.warning("line_flex_reply_failed", status=r.status_code, body=r.text[:200])
        return r.status_code == 200
    except Exception as e:
        log.error("line_reply_flex_error", error=str(e))
        return False


# ── Flex Message Builders ─────────────────────────────────────────────────────

def _flex_row(label: str, value: str, val_color: str = "#111827", val_weight: str = "regular") -> dict:
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {"type": "text", "text": label, "color": "#6B7280", "size": "sm", "flex": 2},
            {
                "type": "text", "text": str(value), "color": val_color, "weight": val_weight,
                "size": "sm", "align": "end", "flex": 3, "wrap": True,
            },
        ],
    }


def build_order_confirm_flex(
    order_id: str, product_name: str, product_code: str,
    quantity_kg: float, total_amount: float, delivery_date: str, confidence: float,
) -> dict:
    conf_pct = f"{confidence * 100:.0f}%"
    conf_color = "#22C55E" if confidence >= 0.9 else "#F59E0B"
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#06C755",
            "contents": [
                {"type": "text", "text": "✅  訂單已建立", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {
                    "type": "box", "layout": "horizontal", "margin": "none",
                    "contents": [
                        {"type": "text", "text": "AI 信心指數", "color": "#9CA3AF", "size": "xs", "flex": 2},
                        {"type": "text", "text": conf_pct, "color": conf_color, "size": "xs",
                         "weight": "bold", "align": "end", "flex": 1},
                    ],
                },
                {"type": "separator", "margin": "sm"},
                _flex_row("訂單編號", order_id, val_weight="bold"),
                _flex_row("品項", f"{product_name} ({product_code})"),
                _flex_row("數量", f"{quantity_kg} kg"),
                _flex_row("交貨日", delivery_date),
                _flex_row("金額", f"NT$ {total_amount:,.0f}", val_color="#065F38", val_weight="bold"),
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "spacing": "xs", "paddingAll": "12px",
            "backgroundColor": "#F0FDF4",
            "contents": [
                {"type": "text", "text": "狀態：待業務確認（DRAFT）", "size": "xs", "color": "#166534", "align": "center"},
                {"type": "text", "text": "確認後將再次通知您，感謝訂購！", "size": "xs", "color": "#4ADE80", "align": "center"},
            ],
        },
    }


def build_human_review_flex(
    customer_name: str, product_code: str,
    quantity_kg: float | None, delivery_date: str, confidence: float,
) -> dict:
    conf_pct = f"{confidence * 100:.0f}%"
    rows: list = [
        {"type": "text", "text": f"您好，{customer_name}", "size": "sm", "color": "#374151"},
        {"type": "separator", "margin": "sm"},
        {
            "type": "box", "layout": "horizontal", "margin": "sm",
            "contents": [
                {"type": "text", "text": "AI 信心指數", "color": "#9CA3AF", "size": "xs", "flex": 2},
                {"type": "text", "text": conf_pct, "color": "#F59E0B", "size": "xs",
                 "weight": "bold", "align": "end", "flex": 1},
            ],
        },
    ]
    if product_code:
        rows.append(_flex_row("解析品項", product_code))
    if quantity_kg is not None:
        rows.append(_flex_row("解析數量", f"{quantity_kg} kg"))
    if delivery_date:
        rows.append(_flex_row("解析交期", delivery_date))
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#F59E0B",
            "contents": [
                {"type": "text", "text": "⚠️  需要業務確認", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {"type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "contents": rows},
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#FFFBEB",
            "contents": [
                {"type": "text", "text": "業務人員將於 24 小時內確認並回覆", "size": "xs",
                 "color": "#92400E", "align": "center", "wrap": True},
            ],
        },
    }


def build_duplicate_flex(original_order_id: str) -> dict:
    body_rows: list = [
        {"type": "text", "text": "60 秒內偵測到相同訂單", "size": "sm", "color": "#374151", "wrap": True},
    ]
    if original_order_id:
        body_rows.append(_flex_row("原始訂單", original_order_id))
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#F97316",
            "contents": [
                {"type": "text", "text": "⚠️  重複訂單攔截", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {"type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "contents": body_rows},
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#FFF7ED",
            "contents": [
                {"type": "text", "text": "請稍候 60 秒後再試，或修改訂單內容",
                 "size": "xs", "color": "#9A3412", "align": "center", "wrap": True},
            ],
        },
    }


def build_error_flex(title: str, message: str, hint: str = "", header_color: str = "#EF4444") -> dict:
    body_contents: list = [
        {"type": "text", "text": message, "size": "sm", "color": "#374151", "wrap": True}
    ]
    if hint:
        body_contents.append({"type": "text", "text": hint, "size": "xs", "color": "#9CA3AF",
                               "wrap": True, "margin": "sm"})
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": header_color,
            "contents": [
                {"type": "text", "text": title, "weight": "bold", "color": "#ffffff", "size": "lg", "wrap": True}
            ],
        },
        "body": {"type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "contents": body_contents},
    }


def build_unbound_flex() -> dict:
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#3B82F6",
            "contents": [
                {"type": "text", "text": "👋  帳號綁定提醒", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": "您的 LINE 帳號尚未綁定系統客戶資料", "size": "sm",
                 "color": "#374151", "wrap": True},
                {"type": "text", "text": "請聯繫業務人員完成帳號綁定後即可直接下單",
                 "size": "xs", "color": "#9CA3AF", "wrap": True, "margin": "sm"},
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#EFF6FF",
            "contents": [
                {"type": "text", "text": "您的 LINE ID 已記錄，業務人員將主動聯繫您",
                 "size": "xs", "color": "#1D4ED8", "align": "center", "wrap": True},
            ],
        },
    }


def build_price_list_flex(products: dict) -> dict:
    rows = []
    for p in products.values():
        rows.append({
            "type": "box", "layout": "horizontal", "margin": "sm",
            "contents": [
                {"type": "text", "text": p["name"], "size": "sm", "flex": 3, "color": "#111827"},
                {"type": "text", "text": p["code"], "size": "xs", "flex": 2,
                 "color": "#9CA3AF", "align": "center"},
                {"type": "text", "text": f"NT$ {p['current_price']:.0f}/{p['unit']}",
                 "size": "sm", "flex": 3, "color": "#065F38", "weight": "bold", "align": "end"},
            ],
        })
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#16A34A",
            "contents": [
                {"type": "text", "text": "💰  即時報價", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {
                    "type": "box", "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "品項", "size": "xs", "color": "#9CA3AF", "flex": 3},
                        {"type": "text", "text": "代碼", "size": "xs", "color": "#9CA3AF", "flex": 2, "align": "center"},
                        {"type": "text", "text": "單價", "size": "xs", "color": "#9CA3AF", "flex": 3, "align": "end"},
                    ],
                },
                {"type": "separator", "margin": "sm"},
                *rows,
                {"type": "text", "text": "價格每日更新，以業務確認為準",
                 "size": "xxs", "color": "#9CA3AF", "margin": "md", "wrap": True},
            ],
        },
    }


def build_my_orders_flex(orders: list, customer_name: str) -> dict:
    STATUS_LABEL = {
        "DRAFT": "待確認", "CONFIRMED": "已確認", "PICKED": "備貨中",
        "SHIPPED": "已出貨", "INVOICED": "已開發票", "CANCELLED": "已取消",
    }
    STATUS_COLOR = {
        "DRAFT": "#9CA3AF", "CONFIRMED": "#2563EB", "PICKED": "#D97706",
        "SHIPPED": "#16A34A", "INVOICED": "#7C3AED", "CANCELLED": "#EF4444",
    }
    if not orders:
        body_contents: list = [
            {"type": "text", "text": f"您好 {customer_name}，目前尚無訂單記錄。",
             "size": "sm", "color": "#6B7280", "wrap": True}
        ]
    else:
        body_contents = [
            {"type": "text", "text": f"您好 {customer_name}，以下是您的近期訂單：",
             "size": "sm", "color": "#374151", "wrap": True},
            {"type": "separator", "margin": "sm"},
        ]
        for o in orders[:5]:
            body_contents += [
                {
                    "type": "box", "layout": "vertical", "margin": "md",
                    "contents": [
                        {
                            "type": "box", "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": o["id"], "size": "xs",
                                 "color": "#6B7280", "flex": 3, "wrap": True},
                                {"type": "text",
                                 "text": STATUS_LABEL.get(o["status"], o["status"]),
                                 "size": "xs", "weight": "bold", "flex": 2, "align": "end",
                                 "color": STATUS_COLOR.get(o["status"], "#6B7280")},
                            ],
                        },
                        {
                            "type": "box", "layout": "horizontal", "margin": "xs",
                            "contents": [
                                {"type": "text",
                                 "text": f"{o.get('product_code','')}  {o.get('quantity_kg',0):.0f}kg",
                                 "size": "sm", "color": "#111827", "flex": 3},
                                {"type": "text", "text": str(o.get("delivery_date", ""))[:10],
                                 "size": "xs", "color": "#9CA3AF", "flex": 2, "align": "end"},
                            ],
                        },
                    ],
                },
                {"type": "separator", "margin": "sm"},
            ]
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#2563EB",
            "contents": [
                {"type": "text", "text": "📦  我的訂單", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {"type": "box", "layout": "vertical", "spacing": "none",
                 "paddingAll": "16px", "contents": body_contents},
    }


def build_delivery_flex(orders: list, customer_name: str) -> dict:
    STATUS_LABEL = {"CONFIRMED": "已確認", "PICKED": "備貨中", "SHIPPED": "已出貨"}
    STATUS_COLOR = {"CONFIRMED": "#2563EB", "PICKED": "#D97706", "SHIPPED": "#16A34A"}
    STATUS_ICON = {"CONFIRMED": "✅", "PICKED": "📦", "SHIPPED": "🚚"}
    active = [o for o in orders if o.get("status") in STATUS_LABEL]
    if not active:
        body_contents: list = [
            {"type": "text", "text": f"您好 {customer_name}，目前無進行中的出貨。",
             "size": "sm", "color": "#6B7280", "wrap": True}
        ]
    else:
        body_contents = [
            {"type": "text", "text": f"您好 {customer_name}，出貨進度如下：",
             "size": "sm", "color": "#374151"},
            {"type": "separator", "margin": "sm"},
        ]
        for o in active[:5]:
            body_contents += [
                {
                    "type": "box", "layout": "vertical", "margin": "md",
                    "contents": [
                        {
                            "type": "box", "layout": "horizontal",
                            "contents": [
                                {"type": "text",
                                 "text": f"{STATUS_ICON.get(o['status'],'')} {STATUS_LABEL.get(o['status'],'')}",
                                 "size": "xs", "weight": "bold", "flex": 2,
                                 "color": STATUS_COLOR.get(o["status"], "#6B7280")},
                                {"type": "text", "text": o["id"], "size": "xs",
                                 "color": "#9CA3AF", "flex": 3, "align": "end", "wrap": True},
                            ],
                        },
                        {
                            "type": "box", "layout": "horizontal", "margin": "xs",
                            "contents": [
                                {"type": "text",
                                 "text": f"{o.get('product_code','')}  {o.get('quantity_kg',0):.0f}kg",
                                 "size": "sm", "color": "#111827", "flex": 3},
                                {"type": "text",
                                 "text": f"預計 {str(o.get('delivery_date',''))[:10]}",
                                 "size": "xs", "color": "#6B7280", "flex": 3, "align": "end"},
                            ],
                        },
                    ],
                },
                {"type": "separator", "margin": "sm"},
            ]
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#0D9488",
            "contents": [
                {"type": "text", "text": "🚚  出貨狀態", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {"type": "box", "layout": "vertical", "spacing": "none",
                 "paddingAll": "16px", "contents": body_contents},
    }


def build_order_guide_flex() -> dict:
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#16483c",
            "contents": [
                {"type": "text", "text": "📝  如何下訂單", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": "直接傳送訊息即可！格式範例：",
                 "size": "sm", "color": "#374151", "wrap": True},
                {"type": "separator", "margin": "sm"},
                {
                    "type": "box", "layout": "vertical", "margin": "md",
                    "backgroundColor": "#F0FDF4", "cornerRadius": "8px", "paddingAll": "10px",
                    "contents": [
                        {"type": "text", "text": "✍️ 範例訊息",
                         "size": "xs", "color": "#166534", "weight": "bold"},
                        {"type": "text", "text": "「我要 100kg 大白菜，12/25 交貨」",
                         "size": "sm", "color": "#111827", "margin": "sm", "wrap": True},
                        {"type": "text", "text": "「美生菜 50kg，下週三到貨」",
                         "size": "sm", "color": "#111827", "margin": "xs", "wrap": True},
                    ],
                },
                {"type": "separator", "margin": "md"},
                {"type": "text", "text": "必要資訊 ✅",
                 "size": "xs", "color": "#6B7280", "margin": "md"},
                *[{"type": "text", "text": t, "size": "sm", "color": "#374151", "margin": "xs"}
                  for t in ["• 品項（美生菜 / 大白菜 / 青花菜）",
                            "• 數量（公斤數）", "• 交貨日期"]],
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px",
            "backgroundColor": "#F0FDF4",
            "contents": [
                {"type": "text", "text": "AI 自動解析，30 秒內完成建單",
                 "size": "xs", "color": "#166534", "align": "center"},
            ],
        },
    }


def build_ai_guide_flex() -> dict:
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#7C3AED",
            "contents": [
                {"type": "text", "text": "🤖  AI 助理", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": "AgriSync AI 可以幫您：",
                 "size": "sm", "color": "#374151"},
                {"type": "separator", "margin": "sm"},
                *[{"type": "text", "text": t, "size": "sm", "color": "#374151",
                   "margin": "sm", "wrap": True}
                  for t in ["📋 自動解析訂單訊息並建單",
                            "🔍 查詢農產品規格與知識（RAG）",
                            "📊 訂單狀態分析與提醒"]],
                {"type": "separator", "margin": "md"},
                {"type": "text", "text": "💡 直接輸入問題或訂單即可使用",
                 "size": "xs", "color": "#7C3AED", "margin": "md", "wrap": True},
                {"type": "text", "text": "例如：「大白菜和美生菜哪個比較耐儲存？」",
                 "size": "xs", "color": "#6B7280", "margin": "xs", "wrap": True},
            ],
        },
    }


def build_contact_flex() -> dict:
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#374151",
            "contents": [
                {"type": "text", "text": "📞  聯絡我們", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                _flex_row("客服專線", "02-2345-6789"),
                _flex_row("Email", "service@agrisync.com"),
                _flex_row("服務時間", "週一至週六 08:00–18:00"),
                {"type": "separator", "margin": "sm"},
                {"type": "text", "text": "緊急事項請直接來電，業務人員 24 小時待命",
                 "size": "xs", "color": "#6B7280", "margin": "sm", "wrap": True},
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px",
            "backgroundColor": "#F9FAFB",
            "contents": [
                {"type": "text", "text": "AgriSync 農產品智慧採購系統",
                 "size": "xs", "color": "#9CA3AF", "align": "center"},
            ],
        },
    }


def build_incomplete_order_hint_flex(
    customer_name: str,
    parsed: dict,
    missing_fields: list,
    attempt: int,
    max_attempts: int = 5,
) -> dict:
    all_fields = [
        ("product_code", "品項（蔬菜種類）"),
        ("quantity_kg", "數量（公斤數）"),
        ("delivery_date", "交貨日期"),
    ]
    checklist_rows = []
    for key, label in all_fields:
        ok = key not in missing_fields and bool(parsed.get(key))
        icon = "✅" if ok else "❌"
        color = "#22C55E" if ok else "#EF4444"
        checklist_rows.append({
            "type": "box", "layout": "horizontal", "margin": "sm",
            "contents": [
                {"type": "text", "text": icon, "size": "sm", "flex": 1, "color": color},
                {"type": "text", "text": label, "size": "sm", "flex": 5, "color": "#374151"},
            ],
        })
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#F59E0B",
            "contents": [
                {
                    "type": "box", "layout": "vertical", "flex": 1,
                    "contents": [
                        {"type": "text", "text": "📋  訂單補充提醒",
                         "weight": "bold", "color": "#ffffff", "size": "lg"},
                        {"type": "text", "text": f"第 {attempt}/{max_attempts} 次嘗試",
                         "color": "#FEF3C7", "size": "xs", "margin": "xs"},
                    ]
                }
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": f"您好 {customer_name}，AI 解析結果如下：",
                 "size": "sm", "color": "#374151", "wrap": True},
                {"type": "separator", "margin": "sm"},
                *checklist_rows,
                {
                    "type": "text",
                    "text": "請補充 ❌ 標示的欄位後重新傳送訊息，例如：\n「我要 100kg 大白菜，12/20 交貨」",
                    "size": "xs", "color": "#6B7280", "wrap": True, "margin": "md",
                },
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px",
            "backgroundColor": "#FFFBEB",
            "contents": [
                {"type": "text",
                 "text": f"剩餘 {max_attempts - attempt} 次機會，超過將轉交業務確認",
                 "size": "xs", "color": "#92400E", "align": "center", "wrap": True},
            ],
        },
    }


def build_unknown_product_flex(attempted_name: str, products: dict) -> dict:
    active = [p for p in products.values() if p.get("status") == "active"]
    product_rows: list = []
    for p in active:
        product_rows.append({
            "type": "box", "layout": "horizontal", "margin": "sm",
            "contents": [
                {"type": "text", "text": f"{p['name']}", "size": "sm", "flex": 3, "color": "#111827"},
                {"type": "text", "text": p["code"], "size": "xs", "flex": 2,
                 "color": "#6B7280", "align": "center"},
                {"type": "text", "text": f"NT${p['current_price']:.0f}/{p.get('unit','kg')}",
                 "size": "sm", "flex": 3, "color": "#065F38", "weight": "bold", "align": "end"},
            ],
        })
    body_contents: list = [
        {"type": "text",
         "text": f"抱歉，「{attempted_name}」目前不在我們的商品目錄中。",
         "size": "sm", "color": "#374151", "wrap": True},
        {"type": "separator", "margin": "sm"},
        {
            "type": "box", "layout": "horizontal", "margin": "sm",
            "contents": [
                {"type": "text", "text": "品項", "size": "xs", "color": "#9CA3AF", "flex": 3},
                {"type": "text", "text": "代碼", "size": "xs", "color": "#9CA3AF", "flex": 2, "align": "center"},
                {"type": "text", "text": "單價", "size": "xs", "color": "#9CA3AF", "flex": 3, "align": "end"},
            ],
        },
        *product_rows,
    ]
    return {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#EF4444",
            "contents": [
                {"type": "text", "text": "❌  商品不在目錄中", "weight": "bold", "color": "#ffffff", "size": "lg"}
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "none", "paddingAll": "16px",
            "contents": body_contents,
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#FEF2F2",
            "contents": [
                {"type": "text",
                 "text": "請重新輸入可用商品名稱或代碼，或回覆「查詢報價」查看完整目錄",
                 "size": "xs", "color": "#991B1B", "align": "center", "wrap": True},
            ],
        },
    }


def build_needs_sales_escalation_flex(customer_name: str) -> dict:
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "horizontal", "paddingAll": "16px",
            "backgroundColor": "#7C3AED",
            "contents": [
                {"type": "text", "text": "👨‍💼  需要業務確認",
                 "weight": "bold", "color": "#ffffff", "size": "lg"},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": f"您好 {customer_name}，感謝您的耐心嘗試。",
                 "size": "sm", "color": "#374151", "wrap": True},
                {"type": "text",
                 "text": "您的訂單已多次解析不完整，業務人員將主動聯繫您協助完成訂購。",
                 "size": "sm", "color": "#374151", "wrap": True, "margin": "sm"},
            ],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px",
            "backgroundColor": "#F5F3FF",
            "contents": [
                {"type": "text", "text": "業務人員將於 24 小時內聯繫您",
                 "size": "xs", "color": "#5B21B6", "align": "center", "wrap": True},
            ],
        },
    }


async def push_text(to: str, text: str) -> bool:
    """Push a proactive message to a LINE userId or groupId."""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not to:
        return False
    payload = {
        "to": to,
        "messages": [{"type": "text", "text": text}],
    }
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(_LINE_PUSH_URL, json=payload, headers=_auth_headers(), timeout=5)
        return r.status_code == 200
    except Exception as e:
        log.error("line_push_error", error=str(e))
        return False


# ── Notification templates ────────────────────────────────────────────────────

async def notify_order_created(line_user_id: str, order_id: str, product_code: str,
                                quantity_kg: float, total_amount: float) -> bool:
    text = (
        f"【AgriSync 訂單收到】\n"
        f"訂單 {order_id} 已進入系統，狀態：待確認\n"
        f"商品：{product_code}  數量：{quantity_kg}kg\n"
        f"金額：NT${total_amount:,.0f}\n"
        f"業務確認後將再次通知您。"
    )
    return await push_text(line_user_id, text)


async def notify_order_status(line_user_id: str, order_id: str, new_status: str,
                               product_code: str, quantity_kg: float) -> bool:
    labels = {
        "CONFIRMED": "已確認（金額鎖定）",
        "PICKED":    "備貨中",
        "SHIPPED":   "已出貨",
        "INVOICED":  "已開發票",
        "CANCELLED": "已取消",
    }
    label = labels.get(new_status, new_status)
    text = (
        f"【AgriSync 訂單更新】\n"
        f"訂單 {order_id} 狀態：{label}\n"
        f"商品：{product_code}  數量：{quantity_kg}kg\n"
        f"如有疑問請聯繫業務人員。"
    )
    return await push_text(line_user_id, text)


async def notify_qc_fail_supplier(line_user_id: str, order_id: str, pesticide_ppm: float) -> bool:
    """P0 food-safety alert — sent to the supplier LINE contact."""
    text = (
        f"【AgriSync 緊急通知 — P0 食安警報】\n"
        f"您供應的批次農藥殘留檢測超標（{pesticide_ppm} ppm，法定限值 0.5 ppm）。\n"
        f"相關批次已進入隔離程序，訂單 {order_id} 暫停出貨。\n"
        f"請於 15 分鐘內聯絡 AgriSync 品管部門說明。\n"
        f"聯絡電話：02-2345-6789"
    )
    return await push_text(line_user_id, text)


async def notify_qc_fail_customer(line_user_id: str, order_id: str) -> bool:
    """Soft delivery-delay notice — sent to the customer. No food-safety details."""
    text = (
        f"【AgriSync 出貨通知】\n"
        f"您好，因部分進貨調整，訂單 {order_id} 的出貨時間可能稍有延後。\n"
        f"業務人員將於 24 小時內主動聯繫您確認最新交期，造成不便敬請見諒。\n"
        f"如有急需，歡迎來電：02-2345-6789"
    )
    return await push_text(line_user_id, text)
