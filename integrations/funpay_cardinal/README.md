# FunPay Cardinal metadata bridge

`steam_cart_bridge.py` is a standalone Cardinal plugin file. Cardinal loads
plugins from its top-level `plugins/` directory; copy this file there and
restart Cardinal to load it.

Configure `CARDBOT_DATA_DIR` in both the Steam Cart Bot and Cardinal process
environments to the **same existing runtime-data directory**. Do not move or
copy the bot's ledger to install the plugin. The bridge refuses to spool an
event when this variable is missing, which prevents it from silently writing
to a different directory.

The plugin writes an atomic, idempotent JSON event under
`funpay_cardinal_inbox/`. It does not call FunPay or Steam APIs, reserve stock,
send messages, or deliver goods. The lot ID exposed by Cardinal is inferred by
Cardinal from the order description; the bridge cross-checks it against the
single local profile-lot candidate and the bot's preview still marks the match
as unverified. A match is not authorization to deliver. This plugin does not
change Cardinal's own auto-delivery setting; keep any separate Cardinal
auto-delivery disabled while validating the integration.

The local bridge tests use isolated fake events. Cardinal is not installed in
this workspace, so compatibility with a running Cardinal instance has not been
accepted or tested.
