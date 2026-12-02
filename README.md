# kb-transform-bot

Telegram bot that turns daily sales reports into accounting "Sale Send Items Transactions" import files.

- One Telegram forum group per transform, with topics **Input**, **Output**, **Instruction**.
- Each transform is a plug-in in `transforms/<key>/` exposing `TRANSFORM` (see `transforms/base.py`).
- Runs in Docker on the VPS; code is downloaded from this repo at container start.
  Secrets (bot token) and learned customer maps are never stored here.

Owner commands: `/claim` (private chat, once), `/setup <key>`, `/topic input|output|instruction`,
`/allow` / `/revoke` (reply to a person), `/members`, `/transforms`. Staff: drop files in Input, `/status`, `/skip`.
