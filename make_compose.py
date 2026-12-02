"""Pack the bot source into one docker-compose.yaml as plain-text configs (no registry or git needed)."""
from pathlib import Path
root = Path(__file__).parent
files = ["bot.py", "transforms/__init__.py", "transforms/base.py", "transforms/dksh/__init__.py",
         "transforms/dksh/seed_memory.json"]
def block(text, indent=6):
    pad = " " * indent
    text = text.replace("$", "$$")  # compose interpolation escape
    return "\n".join(pad + l if l else "" for l in text.splitlines()) or pad
cfg, mounts = [], []
for i, f in enumerate(files):
    name = f"f{i}"
    cfg.append(f"  {name}:\n    content: |\n{block((root / f).read_text() or '#')}\n")
    mounts.append(f"      - source: {name}\n        target: /app/{f}\n")
yaml = f"""services:
  bot:
    image: python:3.12-slim
    restart: unless-stopped
    working_dir: /app
    environment:
      BOT_TOKEN: ${{BOT_TOKEN:-}}
      DATA_DIR: /data
      KEEP_DAYS: "30"
      TZ: Asia/Phnom_Penh
    volumes:
      - data:/data
    configs:
{''.join(mounts)}    command: ["sh", "-c", "pip install -q --root-user-action=ignore python-telegram-bot==21.6 openpyxl==3.1.5 && exec python -u bot.py"]
volumes:
  data:
configs:
{''.join(cfg)}"""
(root / "docker-compose.yaml").write_text(yaml)
print(len(yaml), "bytes")
