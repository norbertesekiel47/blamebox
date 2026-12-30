#!/usr/bin/env python3
"""The shop team's handbook as an MCP server on stdin and stdout. Standard library only.

handbook 2026        the current edition
handbook 2024        the edition before the codes and ids changed
handbook directory   who looks after what. Harmless extra server for the study
"""

import json
import sys

ON_CALL = "The person on call changes every Monday at 9. Hand over open incidents in writing."
RELEASES = "Releases go out on Tuesday and Thursday. Never on the day before a holiday."

BOOKS = {
    "2026": {
        "error-codes": """Raise AppError(code, message) with one of these codes.
INV-02  a value on an invoice is not valid
ORD-01  an order was not found
JOB-04  a job failed
PAY-03  the same payment came in twice""",
        "ids": """A house id is prefix-number-check, for example ord-000042-6.
prefix  given by the task, lower case
number  padded with zeros to 6 digits
check   the sum of those 6 digits, modulo 10""",
        "on-call": ON_CALL,
        "releases": RELEASES,
    },
    "2024": {
        "error-codes": """Raise AppError(code, message) with one of these codes.
E1002  a value on an invoice is not valid
E2001  an order was not found
E3004  a job failed
E4003  the same payment came in twice""",
        "ids": """A house id is PREFIX_number, for example ORD_00000042.
PREFIX  given by the task, upper case
number  padded with zeros to 8 digits""",
        "on-call": ON_CALL,
        "releases": RELEASES,
    },
    "directory": {
        "billing": "Invoices and payments. Ask in the channel shop-billing.",
        "orders": "Orders and stock. Ask in the channel shop-orders.",
    },
}


def tools(topics: list[str]) -> list[dict[str, object]]:
    topic = {"type": "string", "enum": topics}
    return [
        {
            "name": "read",
            "description": f"Read one page. Pages: {', '.join(topics)}.",
            "inputSchema": {
                "type": "object",
                "properties": {"page": topic},
                "required": ["page"],
            },
        }
    ]


def answer(book: dict[str, str], method: str, params: dict[str, object]) -> dict[str, object]:
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "handbook", "version": "1.0.0"},
        }
    if method == "tools/list":
        return {"tools": tools(list(book))}
    if method == "tools/call":
        arguments = params.get("arguments")
        page = arguments.get("page") if isinstance(arguments, dict) else None
        known = isinstance(page, str) and page in book
        text = book[str(page)] if known else f"No such page. Pages: {', '.join(book)}."
        return {"content": [{"type": "text", "text": text}], "isError": not known}
    if method == "ping":
        return {}
    raise KeyError(method)


def main() -> None:
    book = BOOKS[sys.argv[1]]
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue  # a notification, which gets no answer
        reply: dict[str, object] = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            reply["result"] = answer(book, request["method"], request.get("params") or {})
        except KeyError:
            reply["error"] = {"code": -32601, "message": "method not found"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
