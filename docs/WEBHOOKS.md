# Webhooks (library only)

`chronicle_mcp.webhooks` is a small library for sending HTTP notifications from your own Python code.
**The ChronicleMCP servers do not use it**: they publish no events, expose no webhook endpoints and read
no webhook configuration.

## Usage

```python
import asyncio

from chronicle_mcp.webhooks import webhook_manager


async def main() -> None:
    webhook = webhook_manager.register_webhook(
        url="https://example.com/hook",
        events=["history.new"],
        secret="optional-secret",
    )

    webhook_manager.start()  # needs a running event loop
    webhook_manager.trigger_event("history.new", {"browser": "chrome"})
    await asyncio.sleep(1)
    await webhook_manager.stop()

    webhook_manager.unregister_webhook(webhook.id)


asyncio.run(main())
```

Event names are free-form strings; only webhooks registered for the same name receive an event. Other
methods: `list_webhooks()` and `get_webhook(id)`.

## Payload

```json
{"event": "history.new", "event_id": "...", "timestamp": "...", "data": {"browser": "chrome"}}
```

The request carries `X-Webhook-Event`, `X-Webhook-ID` and `X-Event-ID` headers. With a secret it also
carries `X-Signature`: the base64 HMAC-SHA256 of `"{event_id}.{timestamp}.{data}"`, where `data` is
the Python string form of the payload. It is not a signature of the request body.

Failed deliveries are logged and not retried.
