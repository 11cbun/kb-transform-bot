"""Small docker-compose.yaml (<8 KB) that downloads the bot code from a public GitHub repo at start.
The learned customer map (private) travels inside the compose file, not in the repo."""
import sys
from pathlib import Path
repo = sys.argv[1] if len(sys.argv) > 1 else "11cbun/kb-transform-bot"
root = Path(__file__).parent
seed = (root / "transforms/dksh/seed_memory.json").read_text().replace("$", "$$")
dl = ("import io,tarfile,urllib.request as u;"
      f"t=tarfile.open(fileobj=io.BytesIO(u.urlopen('https://codeload.github.com/{repo}/tar.gz/main').read()));"
      "ms=[m for m in t.getmembers() if '/' in m.name];"
      "[setattr(m,'name',m.name.split('/',1)[1]) for m in ms];"
      "t.extractall('/app',members=ms)")
yaml = f"""services:
  bot:
    image: python:3.12-slim
    restart: unless-stopped
    environment:
      BOT_TOKEN: ${{BOT_TOKEN:-}}
      DATA_DIR: /data
      KEEP_DAYS: "30"
      TZ: Asia/Phnom_Penh
    volumes:
      - data:/data
    configs:
      - source: seed
        target: /seed/dksh.json
    command: ["sh", "-c", "pip install -q --root-user-action=ignore python-telegram-bot==21.6 openpyxl==3.1.5 && rm -rf /app && python -c \\"{dl}\\" && cp /seed/dksh.json /app/transforms/dksh/seed_memory.json && cd /app && exec python -u bot.py"]
volumes:
  data:
configs:
  seed:
    content: |
      {seed}
"""
(root / "docker-compose.repo.yaml").write_text(yaml)
print(len(yaml), "bytes")
