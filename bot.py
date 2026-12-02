"""KB Data Transform bot.

One Telegram forum group per transform, with topics Input / Output / Instruction.
Owner commands (private chat or group):
  /claim               first person to send this becomes the owner (only works once)
  /setup <transform>   in a group: link it to a transform and create the topics
  /allow, /revoke      reply to someone's message in the group
  /members             list who may use this group
  /guide               (re)post and pin the how-to sketchnote in Instruction
  /transforms          list installed transforms
Staff (allowed members):
  drop files in Input; answer the bot's questions by replying; /skip; /status
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import time
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from transforms.base import load_all

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("kbbot")

DATA = Path(os.environ.get("DATA_DIR", "/data"))
KEEP_DAYS = int(os.environ.get("KEEP_DAYS", "30"))
PURGE_HOURS = float(os.environ.get("PURGE_HOURS", "16"))  # inputs are deleted this long after #done
TRANSFORMS = load_all()
TOPICS = ("Input", "Output", "Instruction")

DATA.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(DATA / "bot.db", check_same_thread=False)
db.executescript("""
create table if not exists kv(k text primary key, v text);
create table if not exists groups(chat_id integer primary key, transform text,
    input_topic integer, output_topic integer, instr_topic integer);
create table if not exists purge(chat_id integer, msg_id integer, path text, due real);
create table if not exists members(chat_id integer, user_id integer, name text,
    primary key(chat_id, user_id));
""")


# ---------- small storage helpers ----------
def kv_get(k, default=None):
    r = db.execute("select v from kv where k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def kv_set(k, v):
    db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v, ensure_ascii=False)))
    db.commit()


def owner_id():
    return kv_get("owner")


def is_owner(update: Update):
    return update.effective_user and update.effective_user.id == owner_id()


def group(chat_id):
    r = db.execute("select transform,input_topic,output_topic,instr_topic from groups where chat_id=?",
                   (chat_id,)).fetchone()
    return dict(zip(("transform", "input", "output", "instr"), r)) if r else None


def allowed(chat_id, user_id):
    if user_id == owner_id():
        return True
    return db.execute("select 1 from members where chat_id=? and user_id=?", (chat_id, user_id)).fetchone()


def gdir(chat_id) -> Path:
    p = DATA / "groups" / str(chat_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def memory_load(chat_id) -> dict:
    p = gdir(chat_id) / "memory.json"
    return json.loads(p.read_text()) if p.exists() else {}


def memory_save(chat_id, mem):
    mem = {k: v for k, v in mem.items() if k != "once"}
    (gdir(chat_id) / "memory.json").write_text(json.dumps(mem, ensure_ascii=False, indent=1))


def current_files(chat_id) -> dict:
    p = gdir(chat_id) / "current.json"
    return {k: Path(v) for k, v in json.loads(p.read_text()).items()} if p.exists() else {}


def save_current(chat_id, files):
    (gdir(chat_id) / "current.json").write_text(json.dumps({k: str(v) for k, v in files.items()}))


# ---------- one batch = everything posted in Input until #done ----------
def batch_load(chat_id) -> list:
    p = gdir(chat_id) / "batch.json"
    return json.loads(p.read_text()) if p.exists() else []


_locks: dict = {}


def chat_lock(chat_id):
    import asyncio
    return _locks.setdefault(chat_id, asyncio.Lock())


def track(chat_id, *msg_ids):
    ids = batch_load(chat_id) + [i for i in msg_ids if i]
    (gdir(chat_id) / "batch.json").write_text(json.dumps(ids))


async def say(update: Update, text, **kw):
    """Reply in the chat; replies in Input belong to the batch and are cleaned up with it."""
    m = await update.effective_message.reply_text(text, **kw)
    if in_input(update):
        track(update.effective_chat.id, m.message_id)
    return m


def consume_batch(chat_id, extra_paths=()):
    """The batch has been turned into an import file: inputs can't be reused, and they
    (files on the server + messages in Input) are deleted PURGE_HOURS later."""
    due = time.time() + PURGE_HOURS * 3600
    rows = [(chat_id, mid, None, due) for mid in batch_load(chat_id)]
    rows += [(chat_id, None, str(p), due) for p in list(current_files(chat_id).values()) + list(extra_paths)]
    db.executemany("insert into purge values(?,?,?,?)", rows)
    db.commit()
    save_current(chat_id, {})
    (gdir(chat_id) / "batch.json").write_text("[]")


async def purge_loop(app):
    import asyncio
    while True:
        try:
            now = time.time()
            for rowid, chat_id, mid, path in db.execute(
                    "select rowid, chat_id, msg_id, path from purge where due<=?", (now,)).fetchall():
                if mid:
                    try:
                        await app.bot.delete_message(chat_id, mid)
                    except Exception as e:
                        log.info("could not delete message %s: %s", mid, e)
                if path:
                    Path(path).unlink(missing_ok=True)
                db.execute("delete from purge where rowid=?", (rowid,))
            db.commit()
        except Exception:
            log.exception("purge failed")
        await asyncio.sleep(300)


async def refresh_guides(bot):
    """Post the sketchnote again in each group's Instruction topic when it has changed."""
    import hashlib
    for chat_id, tkey, instr in db.execute(
            "select chat_id, transform, instr_topic from groups where instr_topic is not null").fetchall():
        t = TRANSFORMS.get(tkey)
        img = Path(__file__).parent / "transforms" / tkey / "guide.png"
        if not t or not img.exists():
            continue
        ver = hashlib.sha1(img.read_bytes()).hexdigest()
        if kv_get(f"guide:{chat_id}") == ver:
            continue
        try:
            await post_guide(bot, chat_id, t, instr)
            kv_set(f"guide:{chat_id}", ver)
        except Exception as e:
            log.warning("guide refresh failed for %s: %s", chat_id, e)


async def on_start(app):
    await cleanup(None)
    await refresh_guides(app.bot)
    app.create_task(purge_loop(app))


# ---------- owner commands ----------
async def claim(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if owner_id():
        msg = "You are the owner." if is_owner(update) else "This bot already has an owner."
        await update.effective_message.reply_text(msg)
        return
    kv_set("owner", update.effective_user.id)
    log.info("owner claimed by %s", update.effective_user.id)
    await update.effective_message.reply_text("Done, you are now the owner of this bot.")


async def transforms_cmd(update: Update, ctx):
    lines = [f"`{k}`: {t.title}" for k, t in TRANSFORMS.items()]
    await update.effective_message.reply_text("\n".join(lines) or "none", parse_mode=ParseMode.MARKDOWN)


async def setup(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not is_owner(update):
        return
    if chat.type == "private":
        await update.effective_message.reply_text("Run /setup inside the group.")
        return
    if not ctx.args or ctx.args[0] not in TRANSFORMS:
        await update.effective_message.reply_text(
            "Usage: /setup <transform>. Installed: " + ", ".join(TRANSFORMS))
        return
    if not chat.is_forum:
        await update.effective_message.reply_text(
            "Please turn on Topics for this group first (Group settings > Topics), then run /setup again.")
        return
    t = TRANSFORMS[ctx.args[0]]
    old = group(chat.id) or {}
    create = len(ctx.args) > 1 and ctx.args[1] == "new"
    ids = {}
    for name in TOPICS:
        key = {"Input": "input", "Output": "output", "Instruction": "instr"}[name]
        if old.get(key):
            ids[name] = old[key]
        elif create:
            ids[name] = (await ctx.bot.create_forum_topic(chat.id, name)).message_thread_id
        else:
            ids[name] = None
    seed = Path(__file__).parent / "transforms" / t.key / "seed_memory.json"
    if seed.exists() and not (gdir(chat.id) / "memory.json").exists():
        shutil.copy(seed, gdir(chat.id) / "memory.json")
    db.execute("insert or replace into groups values(?,?,?,?,?)",
               (chat.id, t.key, ids["Input"], ids["Output"], ids["Instruction"]))
    db.commit()
    if not all(ids.values()):
        await update.effective_message.reply_text(
            f"This group now runs *{t.title}*.\nNow open each topic and send one command there:\n"
            "• in Input: /topic input\n• in Output: /topic output\n• in Instruction: /topic instruction\n"
            "(or send `/setup " + t.key + " new` and I'll create the topics myself)",
            parse_mode=ParseMode.MARKDOWN)
        return
    await finish_setup(update, ctx, t, ids["Instruction"], ids["Output"])


async def post_guide(bot, chat_id, t, instr):
    """Post the transform's how-to (sketchnote image if it has one) in Instruction and pin it."""
    img = Path(__file__).parent / "transforms" / t.key / "guide.png"
    if img.exists():
        with open(img, "rb") as f:
            msg = await bot.send_photo(chat_id, f, message_thread_id=instr,
                                       caption=t.instructions() + HELP_STAFF, parse_mode=ParseMode.MARKDOWN)
    else:
        msg = await bot.send_message(chat_id, t.instructions() + HELP_STAFF, message_thread_id=instr,
                                     parse_mode=ParseMode.MARKDOWN)
    try:
        await bot.pin_chat_message(chat_id, msg.message_id, disable_notification=True)
    except Exception as e:
        log.warning("pin failed: %s", e)


async def guide(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    g = group(update.effective_chat.id)
    if not is_owner(update) or not g:
        return
    if not g["instr"]:
        await update.effective_message.reply_text("Send /topic instruction inside the Instruction topic first.")
        return
    await post_guide(ctx.bot, update.effective_chat.id, TRANSFORMS[g["transform"]], g["instr"])


async def finish_setup(update, ctx, t, instr, output):
    chat = update.effective_chat
    await post_guide(ctx.bot, chat.id, t, instr)
    for th in (output, instr):
        try:
            await ctx.bot.close_forum_topic(chat.id, th)  # only admins + bot can post
        except Exception as e:
            log.warning("close topic failed: %s", e)
    await ctx.bot.send_message(
        chat.id, f"All set, this group runs *{t.title}*. Reply to a colleague's message with /allow "
        "to let them use it. Files go in Input.", parse_mode=ParseMode.MARKDOWN)


async def topic(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat, m = update.effective_chat, update.effective_message
    g = group(chat.id)
    if not is_owner(update) or not g:
        return
    col = {"input": "input_topic", "output": "output_topic", "instruction": "instr_topic"}.get(
        (ctx.args or [""])[0].lower())
    if not col or not m.is_topic_message:
        await m.reply_text("Send this inside a topic: /topic input, /topic output or /topic instruction")
        return
    db.execute(f"update groups set {col}=? where chat_id=?", (m.message_thread_id, chat.id))
    db.commit()
    await m.reply_text(f"OK, this topic is {ctx.args[0].capitalize()}.")
    g = group(chat.id)
    if g["input"] and g["output"] and g["instr"]:
        await finish_setup(update, ctx, TRANSFORMS[g["transform"]], g["instr"], g["output"])


HELP_STAFF = ("\n\nWhen all files are in, send #done. If the bot asks a question in Input, reply to its message with the answers. "
              "Send /status in Input to see which files it has.")


async def allow(update: Update, ctx, grant=True):
    if not is_owner(update) or not group(update.effective_chat.id):
        return
    target = update.effective_message.reply_to_message
    if not target or not target.from_user or target.from_user.is_bot or \
            (target.forum_topic_created is not None):
        await update.effective_message.reply_text("Reply to a message from the person, then send /allow or /revoke.")
        return
    u = target.from_user
    if grant:
        db.execute("insert or replace into members values(?,?,?)", (update.effective_chat.id, u.id, u.full_name))
        text = f"{u.full_name} can now use this group."
    else:
        db.execute("delete from members where chat_id=? and user_id=?", (update.effective_chat.id, u.id))
        text = f"{u.full_name} can no longer use this group."
    db.commit()
    await update.effective_message.reply_text(text)


async def revoke(update, ctx):
    await allow(update, ctx, grant=False)


async def members(update: Update, ctx):
    if not is_owner(update):
        return
    rows = db.execute("select name from members where chat_id=?", (update.effective_chat.id,)).fetchall()
    await update.effective_message.reply_text("Allowed: " + (", ".join(r[0] for r in rows) or "nobody yet"))


# ---------- staff flow ----------
def in_input(update: Update):
    g = group(update.effective_chat.id)
    m = update.effective_message
    return g if g and m and m.message_thread_id == g["input"] else None


async def status(update: Update, ctx):
    g = in_input(update)
    if not g or not allowed(update.effective_chat.id, update.effective_user.id):
        return
    track(update.effective_chat.id, update.effective_message.message_id)
    t = TRANSFORMS[g["transform"]]
    files = current_files(update.effective_chat.id)
    lines = [f"{'✅' if r in files else '⬜'} {d}" + (f"  ({files[r].name})" if r in files else "")
             for r, d in t.inputs.items()]
    await say(update, "\n".join(lines))


async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    g = in_input(update)
    if not g:
        return
    chat_id, user = update.effective_chat.id, update.effective_user
    if not allowed(chat_id, user.id):
        await say(update, "You're not allowed to use this group yet. Ask the owner.")
        return
    track(chat_id, update.effective_message.message_id)
    t = TRANSFORMS[g["transform"]]
    doc = update.effective_message.document
    if not (doc.file_name or "").lower().endswith((".xlsx", ".xlsm")):
        await say(update, "Please send Excel files (.xlsx).")
        return
    day_dir = gdir(chat_id) / "files" / time.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    path = day_dir / f"{int(time.time())}_{doc.file_name}"
    await (await doc.get_file()).download_to_drive(path)
    role = t.classify(path)
    if not role:
        await say(update, 
            "I don't recognise this file. I need:\n" + "\n".join(f"• {d}" for d in t.inputs.values()))
        return
    async with chat_lock(chat_id):  # files sent together (an album) arrive back to back
        files = current_files(chat_id)  # the open batch; it is emptied only when #done is used up
        files[role] = path              # same kind of file again = replace it
        save_current(chat_id, files)
    missing = [d for r, d in t.inputs.items() if r not in files]
    msg = f"Got the {t.inputs[role]}."
    if missing:
        msg += "\nStill need:\n" + "\n".join(f"• {d}" for d in missing)
    else:
        msg += "\nI have everything. Send #done to make the import file."
    if "#done" in (update.effective_message.caption or "").lower():
        await done(update, ctx)  # '#done' written as the file's caption
        return
    await say(update, msg)


async def done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """#done in Input: the upload is complete, run the transform."""
    g = in_input(update)
    chat_id = update.effective_chat.id
    if not g or not allowed(chat_id, update.effective_user.id):
        return
    track(chat_id, update.effective_message.message_id)
    t = TRANSFORMS[g["transform"]]
    files = current_files(chat_id)
    missing = [d for r, d in t.inputs.items() if r not in files]
    if missing:
        await say(update, 
            "I can't start yet. Still need:\n" + "\n".join(f"• {d}" for d in missing))
        return
    await say(update, "Working on it…")
    await run_transform(update, ctx, g, t, files)


async def run_transform(update, ctx, g, t, files, once=None, force=False):
    chat_id = update.effective_chat.id
    mem = memory_load(chat_id)
    if once:
        mem["once"] = once
    out_dir = gdir(chat_id) / "out"
    out_dir.mkdir(exist_ok=True)
    try:
        res = t.run(files, out_dir, mem)
    except Exception as e:
        log.exception("transform failed")
        await say(update, f"Sorry, the transform failed: {e}")
        return
    memory_save(chat_id, mem)
    if res.missing and not force:
        ctx.chat_data["pending"] = {"once": once or {}}
        q = await say(update, t.help_missing(res.missing), parse_mode=ParseMode.MARKDOWN)
        ctx.chat_data["question_id"] = q.message_id
        return
    ctx.chat_data.pop("pending", None)
    await cleanup(None)
    caption = res.summary + ("\n\n⚠️ " + "\n\n⚠️ ".join(res.warnings) if res.warnings else "")
    with open(res.output, "rb") as f:
        await ctx.bot.send_document(chat_id, f, filename=res.output.name, message_thread_id=g["output"],
                                    caption=caption[:1024])
    if len(caption) > 1024:
        await ctx.bot.send_message(chat_id, caption[1024:4000], message_thread_id=g["output"])
    for extra in res.extra:
        with open(extra, "rb") as f:
            await ctx.bot.send_document(chat_id, f, filename=extra.name, message_thread_id=g["output"])
    await ctx.bot.send_message(chat_id, "___________________\n___________________",
                               message_thread_id=g["output"])
    consume_batch(chat_id, [res.output, *res.extra])
    what = "the file is" if not res.extra else f"the {1 + len(res.extra)} files are"
    await say(update, f"Done, {what} in Output. These input files are used up and will be "
                      f"deleted here in {PURGE_HOURS:g} hours.")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if "#done" in (update.effective_message.text or "").lower():
        await done(update, ctx)
        return
    g = in_input(update)
    if not g or "pending" not in ctx.chat_data or not allowed(update.effective_chat.id, update.effective_user.id):
        return
    m = update.effective_message
    if not m.reply_to_message or m.reply_to_message.message_id != ctx.chat_data.get("question_id"):
        return
    track(update.effective_chat.id, m.message_id)
    t = TRANSFORMS[g["transform"]]
    files = current_files(update.effective_chat.id)
    mem = memory_load(update.effective_chat.id)
    once, errors = t.apply_answers(m.text, files, mem)
    memory_save(update.effective_chat.id, mem)
    once = {**ctx.chat_data["pending"]["once"], **once}
    if errors:
        await say(update, "Not saved:\n" + "\n".join(errors))
    await run_transform(update, ctx, g, t, files, once=once)


async def skip(update: Update, ctx):
    g = in_input(update)
    if not g or "pending" not in ctx.chat_data or not allowed(update.effective_chat.id, update.effective_user.id):
        return
    track(update.effective_chat.id, update.effective_message.message_id)
    t = TRANSFORMS[g["transform"]]
    await run_transform(update, ctx, g, t, current_files(update.effective_chat.id),
                        once=ctx.chat_data["pending"]["once"], force=True)


async def cleanup(_):
    cutoff = time.time() - KEEP_DAYS * 86400
    keep = set()
    for (cid,) in db.execute("select chat_id from groups"):
        keep |= {str(p) for p in current_files(cid).values()}
    for d in (DATA / "groups").glob("*/files/*"):
        if d.is_dir() and d.stat().st_mtime < cutoff:
            for f in d.iterdir():
                if str(f) not in keep:
                    f.unlink()
            if not any(d.iterdir()):
                shutil.rmtree(d)


def main():
    import re
    token = re.sub(r"[^0-9A-Za-z:_-]", "", os.environ.get("BOT_TOKEN", ""))  # drop stray \r, quotes, spaces
    if not token:
        log.error("BOT_TOKEN is not set. Add it to this project's environment and restart.")
        while True:
            time.sleep(3600)
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("claim", claim))
    app.add_handler(CommandHandler("setup", setup))
    app.add_handler(CommandHandler("topic", topic))
    app.add_handler(CommandHandler("guide", guide))
    app.add_handler(CommandHandler("allow", allow))
    app.add_handler(CommandHandler("revoke", revoke))
    app.add_handler(CommandHandler("members", members))
    app.add_handler(CommandHandler("transforms", transforms_cmd))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("skip", skip))
    app.add_handler(MessageHandler(filters.Document.ALL & filters.ChatType.GROUPS, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS, on_text))
    app.post_init = on_start
    log.info("transforms: %s", ", ".join(TRANSFORMS))
    from telegram.error import InvalidToken
    try:
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    except InvalidToken:  # don't crash-loop (and don't print the token) on a bad token
        log.error("Telegram rejected BOT_TOKEN. Set a fresh token from BotFather and restart.")
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    main()
