"""NameLume. A single aiogram long poller, private chats only."""
import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto, Message

import engine
import ui
import visual
from availability import check_availability
from storage import Store
from workers import Jobs

log = logging.getLogger("namelume")
MAX_INPUT = 65536


def user_text(text, s):
    t = ui.tr(s)
    parts = [x for x in re.split(r"[\s,;]+", text.strip()) if x]
    if not 1 <= len(parts) <= 500:
        raise ValueError(t("Пришли от 1 до 500 имён.", "Send 1–500 usernames."))
    bad = [x for x in parts if not engine.valid_username(x)]
    if bad:
        raise ValueError(t("Проверь формат имён (4–32 символа): ", "Check usernames (4–32 characters): ")
                         + ui.short(", ".join(bad[:3]), 64))
    return list(dict.fromkeys(x.removeprefix("@").lower() for x in parts))


def show_list(s, names, source, data=None):
    info = data or {}
    s.update(names=names, original=names, source=source, stats=info, page=0, order="default",
             avail={}, resume=(info.get("status") in {"limit","timeout","cancelled","interrupted"}
                               and info.get("cursor") is not None))
    if source=="check" and len(names)==1:
        s["name"]=names[0]
        return "detail"
    return "results"


async def get_input(m, bot, s):
    t=ui.tr(s)
    if m.document:
        doc=m.document
        if not (doc.file_name or "").lower().endswith(".txt") or not 1 <= (doc.file_size or 0) <= MAX_INPUT:
            raise ValueError(t("Только TXT до 64 КиБ.", "TXT only, up to 64 KiB."))
        data=await bot.download(doc, timeout=12)
        chunk=data.read(MAX_INPUT+1)
        if len(chunk)>MAX_INPUT:
            raise ValueError(t("Файл слишком большой.", "File too large."))
        try:
            return chunk.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(t("Нужен текст в UTF-8.", "Use UTF-8 text.")) from None
    if not m.text:
        raise ValueError(t("Нужен текст.", "Send text."))
    return m.text.strip()


class App:
    def __init__(self,store,jobs,admins,styles=True):
        self.store=store
        self.jobs=jobs
        self.admins=set(admins)
        self.store.admin_ids=self.admins
        self.styles=styles
        self.photos={}
        self.busy=set()
        self.render_slots=asyncio.Semaphore(3)

    async def paint(self,bot,uid,s,view,*,page=None,error=None):
        section,caption,kb,arg=page or ui.screen(s,view,self.store,uid,uid in self.admins)
        if error:
            caption="<b>"+ui.esc(ui.short(error,140))+"</b>\n\n"+caption
        if not self.styles and kb:
            for row in kb.inline_keyboard:
                for b in row:
                    b.style=None
        allowed=[b.callback_data for row in kb.inline_keyboard for b in row if b.callback_data] if kb else []
        lang=s["lang"]
        msg_id=s.get("msg_id")
        static=arg is None
        key=section+":"+lang
        if not static:
            key+=":"+json.dumps(arg,separators=(",",":"))
        edits=dict(chat_id=uid,message_id=msg_id)
        kwargs=dict(caption=caption,parse_mode="HTML")
        local=None

        async def media():
            nonlocal local
            if static and key in self.photos:
                return self.photos[key]
            if local is None:
                async with self.render_slots:
                    fn=visual.banner if static else getattr(visual,section)
                    local=await asyncio.to_thread(fn,section if static else arg,lang)
            return BufferedInputFile(local,filename="namelume.png")

        result=None
        if msg_id:
            try:
                if s.get("image")==key:
                    result=await bot.edit_message_caption(**edits,**kwargs,reply_markup=kb)
                else:
                    result=await bot.edit_message_media(
                        **edits,media=InputMediaPhoto(media=await media(),**kwargs),reply_markup=kb)
            except TelegramBadRequest as exc:
                why=str(exc).lower()
                if "not modified" in why:
                    result=True
                elif "not found" not in why and "can't be edited" not in why:
                    raise
        if result is None:
            result=await bot.send_photo(chat_id=uid,photo=await media(),**kwargs,reply_markup=kb)
        if not isinstance(result,bool):
            msg_id=result.message_id
            if static and result.photo:
                self.photos[key]=result.photo[-1].file_id
        s.update(msg_id=msg_id,image=key,allowed=allowed,screen=view)
        self.store.save(uid,**s)

    async def on_text(self,m,bot,s):
        uid=m.from_user.id
        t=ui.tr(s)
        key=s.get("pending") or "check"
        if m.document and key!="check":
            raise ValueError(t("Пришли текст, а не файл.","Send text instead of a file."))
        value=await get_input(m,bot,s)
        if key=="check":
            names=user_text(value,s)
            view=show_list(s,names,"check")
        elif key in ("save","rename"):
            if not value or len(value)>32 or not value.isprintable():
                raise ValueError(ui.input_help(key,t))
            if key=="save":
                self.store.preset_save(uid,value,s["filters"])
            else:
                self.store.preset_rename(uid,s["oldname"],value)
            view="saved"
        else:
            ui.apply_input(s["filters"],key,value,s["lang"])
            view="filters"
        s["pending"]=""
        return view

    async def search(self,action,uid,s,bot):
        t=ui.tr(s)
        f=s["filters"]
        cont=action=="continue"
        if action in ("continue","repeat"):
            f=s["filters"]=s["last_filters"].copy()
        if not cont and f["mode"]=="random":
            f["seed"]=engine.defaults()["seed"]
        await asyncio.to_thread(engine.validate,f,lang=s["lang"])
        if f["limit"]>int(self.store.setting("max_results",500)):
            raise ValueError(t("Уменьши число результатов до ","Reduce the result count to ")+str(self.store.setting("max_results")))
        old_names=s["original"] if cont else []
        cursor=s["stats"]["cursor"] if cont else None
        s.update(stats={},last_filters=f.copy())
        await self.paint(bot,uid,s,"running")
        stamp=time.monotonic()

        async def progress(part):
            nonlocal stamp
            if time.monotonic()-stamp < 2:
                return
            stamp=time.monotonic()
            s["stats"]=part
            try:
                await self.paint(bot,uid,s,"running")
            except TelegramRetryAfter as e:
                stamp+=e.retry_after
            except TelegramAPIError:
                pass

        result=await self.jobs.run(uid,f,progress=progress,cursor=cursor)
        names=list(dict.fromkeys(old_names+result["names"]))[:2500]
        return show_list(s,names,"search",result)

    async def click(self,action,uid,s,bot):
        t=ui.tr(s)
        f=s["filters"]
        op,_,arg=action.partition(":")
        s["pending"]=""
        if action=="saved":
            s["presets_page"]=0
        if op=="savedpage":
            s["presets_page"]=int(arg)
            return "saved"
        if op=="ask":
            s["pending"]=arg
            return "input"
        if op=="remove":
            d=engine.defaults()
            if arg.endswith("_count"):
                kind=arg.split("_")[0]
                for prefix in ("min_","max_"):
                    f[prefix+kind]=d[prefix+kind]
            else:
                f[arg]=d[arg]
            if arg=="mask" and f["mode"]=="mask":
                f["mode"]="random"
            return "filters"
        if op=="reset":
            s["filters"]=engine.defaults()
            return "filters"
        if op=="color":
            i=int(arg)
            if i in f["colors"]:
                f["colors"].remove(i)
            elif len(f["colors"])<3:
                f["colors"].append(i)
            return "colors"
        if op in ("anycolor","nocolor"):
            f["colors"]=[]
            return "colors" if op=="nocolor" else "filters"
        if op=="tri" and arg:
            ui.update_tri(f,arg)
            return "tri" if s.get("screen")=="tri" else "filters"
        if op=="clearwords":
            f.update(words=[],exclude=[],position="any",pos=1)
            return "words"
        if op=="pos":
            f["position"]=arg
            return "filters"
        if op=="length" and arg:
            f.update(min_len=int(arg),max_len=int(arg))
            return "filters"
        if op=="limit" and arg:
            f["limit"]=int(arg)
            return "filters"
        if op=="mode":
            if arg=="dictionary":
                return "dictionaries"
            if arg=="mask" and not f["mask"]:
                s["pending"]="mask"
                return "input"
            f["mode"]=arg
            return "filters"
        if op=="dict":
            f.update(mode="dictionary",dictionary=arg)
            return "filters"
        if op=="preset":
            s["filters"]=engine.apply_preset(arg)
            return "filters"
        if op=="quick" and arg:
            s["filters"]=engine.defaults() if arg=="random" else engine.apply_preset(arg)
            s["filters"].update(limit=10)
            return await self.search("run",uid,s,bot)
        if op=="lang":
            s.update(lang=arg,avail={})
            return "settings"
        if op=="switch":
            s[arg]=not s.get(arg)
            return "settings"
        if op in ("load","drop","rename"):
            rec=self.store.presets(uid)[int(arg)]
            if op=="load":
                s["filters"]=rec["filters"]
                return "filters"
            if op=="drop":
                self.store.preset_delete(uid,rec["name"])
                return "saved"
            s.update(pending="rename",oldname=rec["name"])
            return "input"
        if op=="history" and arg:
            rec=next((x for x in self.store.history(uid) if x["id"]==int(arg)),None)
            if not rec:
                return "history"
            s.update(filters=rec["filters"],last_filters=rec["filters"].copy())
            return show_list(s,rec.get("names",[]),"history",rec)
        if op=="confirmhistory":
            self.store.history_clear(uid)
            if s.get("source") in {"history","search"}:
                s.update(source="",names=[],original=[],stats={},last_filters={},avail={},name="")
            return "history"
        if op=="favorites":
            return show_list(s,self.store.favorites(uid),"favorites")
        if op=="detail":
            s["name"]=s["names"][int(arg)]
            return "detail"
        if op=="fav":
            self.store.fav_toggle(uid,s["name"])
            if s["source"]=="favorites":
                s["names"]=s["original"]=self.store.favorites(uid)
                s["order"]="default"
            return "detail"
        if op=="lookup":
            name=s["name"]
            s.setdefault("avail",{})[name]=await check_availability(bot,name,uid,s["lang"])
            return "detail"
        if op=="sort":
            keys={"default":None,"score":lambda x:-engine.score(x),"length":len,
                  "color":ui.color_index,"name":str}
            s["order"]=list(keys)[(list(keys).index(s["order"])+1)%len(keys)]
            s["page"]=0
            key=keys[s["order"]]
            s["names"]=await asyncio.to_thread(sorted,s["original"],key=key) if key else s["original"]
            return "results"
        if op=="page":
            s["page"]=int(arg)
            return "results"
        if op=="view":
            s["cards"]=not s.get("cards")
            return "results"
        if op=="send":
            data=await asyncio.to_thread(ui.export,s["names"],arg,s.get("avail"))
            await bot.send_document(uid,BufferedInputFile(data,filename="namelume."+arg))
            return "results"
        if op in ("run","continue","repeat"):
            return await self.search(op,uid,s,bot)
        return action


    async def dispatch(self,event,bot:Bot):
        cb=isinstance(event,CallbackQuery)
        user=event.from_user
        msg=event.message if cb else event
        if not user or user.is_bot or not msg or msg.chat.type!="private" or msg.chat.id!=user.id:
            return
        uid=user.id
        db=self.store
        s=db.touch(uid,user.language_code or "en")
        s.update(filters={**engine.defaults(),**s["filters"]})
        s.setdefault("notifications",True)
        t=ui.tr(s)
        command=((msg.text or "").split() or [""])[0].split("@")[0] if not cb else ""
        action=(event.data or "") if cb else {
            "/admin":"adm:home","/start":"welcome","/menu":"home","/search":"filters",
            "/help":"info","/check":"ask:check","/stop":"unsubscribe",
            "/settings":"settings","/cancel":"home"
        }.get(command,"")
        is_admin=uid in self.admins
        reason=None
        if s.get("blocked") or (not is_admin and db.setting("maintenance",False)):
            reason=t("Бот сейчас недоступен.","Bot temporarily unavailable.")
        elif cb and (msg.message_id!=s.get("msg_id") or action not in s.get("allowed",[])):
            reason=t("Кнопка устарела. Открой /start","Expired. Open /start")
        elif action=="stop" or command=="/cancel" and uid in self.busy:
            cancelled=self.jobs.cancel(uid)
            if cancelled or uid in self.busy:
                reason=t("Останавливаю…","Stopping…") if cancelled else t("Подожди секунду.","One moment.")
            else:
                action="history"
        elif not db.allowed(uid,"ui",limit=18,seconds=5):
            if cb:
                reason=t("Слишком быстро. Подожди немного.","Too fast. Wait a moment.")
            else:
                return
        elif uid in self.busy:
            reason=t("Ещё обрабатываю предыдущее действие.","Still processing your previous action.")
        elif action.startswith("color:"):
            cols=s["filters"]["colors"]
            if int(action.split(":")[1]) not in cols and len(cols)>=3:
                reason=t("Максимум 3 цвета. Сними один и попробуй снова.","Up to 3 colors. Deselect one first.")
        if reason or action=="noop":
            if cb:
                await bot.answer_callback_query(event.id,text=reason)
            elif db.allowed(uid,"notice",limit=1,seconds=8):
                await bot.send_message(uid,reason)
            return
        self.busy.add(uid)
        try:
            if cb:
                try:
                    await bot.answer_callback_query(event.id)
                except TelegramBadRequest:
                    return
            if action=="welcome":
                s.update(msg_id=None,image=None)
            pending=s.get("pending") or ""
            if action.startswith("adm:") or (not action and pending.startswith("adm:")):
                if not is_admin:
                    return
                text=None if action else (msg.text or "")
                from admin import admin
                body,buttons=await admin(action or pending,uid,bot,db,self.jobs,text,s["lang"])
                s.update(db.touch(uid))
                await self.paint(bot,uid,s,"admin",page=("admin",ui.esc(body),buttons,None))
                return
            try:
                if action=="unsubscribe":
                    s.update(notifications=False,pending="")
                    view="settings"
                elif action:
                    view=await self.click(action,uid,s,bot)
                else:
                    view=await self.on_text(msg,bot,s)
                await self.paint(bot,uid,s,view)
            except ValueError as exc:
                view="input" if s.get("pending") else "filters"
                await self.paint(bot,uid,s,view,error=str(exc))
        except TelegramRetryAfter as e:
            db.log_error(e)
            # Do not retry destructive operations, exports or broadcasts.
            if s.get("screen")=="running" and e.retry_after<=15:
                await asyncio.sleep(e.retry_after+0.2)
                await self.paint(bot,uid,s,"history")
        except Exception as exc:
            db.log_error(exc)
            log.error(json.dumps({"event":"update_failed","type":type(exc).__name__}))
            try:
                await bot.send_message(uid,t("Не получилось. Открой /start. Поиски доступны в истории.",
                                             "Something went wrong. Use /start. Check search history."))
            except TelegramAPIError:
                pass
        finally:
            self.busy.discard(uid)


def make_router(store,jobs,admins,styles=True):
    app=App(store,jobs,admins,styles)
    router=Router(name="namelume")
    router.message.register(app.dispatch)
    router.callback_query.register(app.dispatch)
    return router


async def main():
    token=os.environ.get("BOT_TOKEN","").strip()
    if not token:
        raise SystemExit("Set BOT_TOKEN in .env")
    ids={int(i.strip()) for i in os.getenv("ADMIN_IDS","").split(",") if i.strip()}
    if any(i<=0 for i in ids):
        raise SystemExit("ADMIN_IDS: positive user IDs only")
    path=Path(os.getenv("DB_PATH","data/namelume.db"))
    path.parent.mkdir(parents=True,exist_ok=True)
    styles=os.getenv("BUTTON_STYLES","1").lower() not in ("0","false","no")
    db=Store(str(path))
    jobs=Jobs(db,workers=int(os.getenv("WORKERS","2")))
    dp=Dispatcher()
    dp.include_router(make_router(db,jobs,ids,styles))
    try:
        async with Bot(token) as bot:
            log.warning(json.dumps({"event":"starting","workers":jobs.workers}))
            await dp.start_polling(bot,allowed_updates=["message","callback_query"],
                                   close_bot_session=False,tasks_concurrency_limit=128)
    finally:
        await jobs.close()
        db.close()


if __name__=="__main__":
    logging.basicConfig(level=logging.WARNING,format="%(message)s")
    # Keep exception data and request URLs out of logs.
    logging.getLogger("aiogram").setLevel(logging.CRITICAL)
    try:
        asyncio.run(main())
    except Exception as exc:
        log.error(json.dumps({"event":"startup_or_polling_failed","type":type(exc).__name__}))
        raise SystemExit(1) from None

