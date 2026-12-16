"""NameLume — UI-only state transitions. No network calls."""
import csv
import html
import io
import json
import re
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
import engine
from colors import COLORS, COLOR_VERIFIED, java_hash, color_index
from availability import fragment_url, telegram_url

def esc(x):
    return html.escape(str(x), quote=True)

def colorname(i):
    c = COLORS[i]
    return c.name if hasattr(c, "name") else c["name"] if isinstance(c,dict) else c[0]

TRI = {
    "digits": ("Цифры","Digits"), "underscore": ("Подчёрк.","Underscore"),
    "vowels": ("Гласные","Vowels"), "repeats": ("Повторы","Repeats"),
    "sequence": ("По порядку","Sequence"), "repeat_digits": ("Повтор цифр","Digit repeats"),
    "mirror": ("Зеркало","Mirror"), "alternating": ("Чередование","Alternation"),
}
ADV = {
    "allow_letters": ("Буквы: допуск","Allow letters"),
    "deny_letters": ("Буквы: запрет","Deny letters"),
    "allow_digits": ("Цифры: допуск","Allow digits"),
    "deny_digits": ("Цифры: запрет","Deny digits"),
    "digits_count": ("Кол-во цифр","Digit count"),
    "us_count": ("Кол-во _","Underscore count"),
    "unique_count": ("Уникальные","Unique count"),
    "first": ("Первый знак","First character"),
    "last": ("Последний знак","Last character"),
    "exclude": ("Без сочетаний","Exclude terms"),
}
MODES = {"random": ("Случайный","Random"), "sequential": ("По порядку","Sequential"),
         "exhaustive": ("Исчерпывающий","Exhaustive"), "dictionary": ("Словари","Dictionaries"),
         "mask": ("По маске","Masked")}
POSITIONS = {"any": ("Где угодно","Anywhere"), "start": ("В начале","At start"),
    "end": ("В конце","At end"), "middle": ("В центре","Centered"),
    "inside": ("Не по краям","Interior"), "at": ("Позиция","Position")}
PRESETS = {
    "black":"Black usernames", "neon":"Neon usernames","four":"4-letter collectibles",
    "clean":"Clean usernames","rare":"Rare patterns","brand":"Brandable names",
    "palindrome":"Palindrome","blocks":"ABC × 2","mirror":"Mirror","repeat":"Double",
    "letters_seq":"ABC…","digits_seq":"123…","letters":"Letters only",
    "short":"Shortest","pronounce":"CVC","english":"English style",
    "gaming":"Gaming","minimal":"Minimal"
}
DICTS = {"all":("Все","All"),"english":("Английские","English"),"russian":("Транслит","Romanized RU"),
    "names":("Имена","Names"),"gaming":("Игровые","Gaming"),"it":("IT","IT"),
    "crypto":("Крипто","Crypto"),"brand":("Бренды","Brands")}

def btn(text, data=None, style=None, url=None):
    return InlineKeyboardButton(text=text,callback_data=data,url=url,**({"style":style} if style else {}))

def rows(items, width=2):
    return [items[i:i+width] for i in range(0,len(items),width)]

def keyboard(lines):
    return InlineKeyboardMarkup(inline_keyboard=lines)

def tr(s):
    return lambda ru,en: ru if s.get("lang")=="ru" else en

def spec(f):
    return str(f["min_len"]) if f["min_len"]==f["max_len"] else f'{f["min_len"]}–{f["max_len"]}'

def short(text, count=20):
    text=str(text)
    return text if len(text)<=count else text[:count-1]+"…"

def update_tri(f,k):
    if k not in TRI:
        raise ValueError(k)
    f[k]={0:-1,-1:1,1:0}[f[k]]

def input_help(k,t):
    if k=="mask":
        return t("L буква · D цифра · V гласная · C согласная · ? любой · _ подчёркивание","L letter · D digit · V vowel · C consonant · ? any · _ underscore")+"\n<code>snowy??</code> · <code>CVCVC</code> · <code>LLLDD</code>\n"+t("Обратный слеш экранирует знак: ","Backslash escapes a token: ")+r"<code>\L</code>"
    if k=="check":
        return t("Пришли @имя, список через пробел или файл TXT (UTF-8, до 64 КиБ, до 500 имён).","Send @name, space-separated names or a UTF-8 TXT file (up to 64 KiB, 500 names).")

    if k in {"words","exclude"}:
        return t("До 6 фрагментов через пробел или запятую.","Up to 6 terms, separated by a space or comma.")+"\n<code>snowy fox</code>"
    if k=="limit":
        return t("Количество результатов: 1–500.","Result count: 1–500.")
    if k in {"save","rename"}:
        return t("Имя пресета, до 32 знаков.","Preset name, up to 32 characters.")
    if k in ADV:
        hint=t(*ADV[k])
        if k.endswith("_count"):
            return hint+t(": одно число или диапазон, например 1-3.",": enter one number or a range like 1-3.")
        return hint+t(": введи символы без пробела.",": enter characters without spaces.")
    return {"exact":t("Точная длина: 4–32.","Exact length: 4–32."),
            "range":t("Диапазон, например 5-9.","Range, for example 5-9."),
            "minimum":t("Минимум: 4–32.","Minimum: 4–32."),
            "maximum":t("Максимум: 4–32.","Maximum: 4–32."),
            "pos":t("Номер позиции, начиная с 1.","Position, starting at 1.")}[k]

def apply_input(f,k,value,lang):
    t=tr({"lang":lang})
    v=value.strip()
    bad=t("Проверь формат и диапазон значений.","Check the input format and bounds.")
    def one(x,lo,hi):
        if not re.fullmatch(r"[0-9]{1,3}",x) or not lo<=int(x)<=hi:
            raise ValueError(bad)
        return int(x)
    def pair(lo,hi):
        a=re.split(r"\s*[-–:]\s*",v)
        if len(a)>2:
            raise ValueError(bad)
        low=one(a[0],lo,hi)
        return low,one(a[-1],low,hi)
    if k=="limit":
        f[k]=one(v,1,500)
    elif k=="pos":
        f[k]=one(v,1,32)
        f["position"]="at"
    elif k in {"exact","range","minimum","maximum"}:
        if k=="range":
            low,high=pair(4,32)
        else:
            n=one(v,4,32)
            low,high={"exact":(n,n),"minimum":(n,32),"maximum":(4,n)}[k]
        f.update(min_len=low,max_len=high)
    elif k=="mask":
        if len(v)>64 or not re.fullmatch(r"(?:\\[A-Za-z0-9_]|[A-Za-z0-9_?]){4,32}",v):
            raise ValueError(bad)
        n=len(v.replace(chr(92),""))
        f.update(mask=v,mode="mask",min_len=n,max_len=n)
    elif k in {"words","exclude"}:
        a=list(dict.fromkeys(re.split(r"[\s,]+",v.lower())))
        if not 1<=len(a)<=6 or not all(re.fullmatch("[a-z0-9_]{1,32}",x) for x in a):
            raise ValueError(bad)
        f[k]=a
    elif k in ADV and k.endswith("_count"):
        n=k.split("_")[0]
        lo,hi=pair(int(n=="unique"),32)
        f["min_"+n],f["max_"+n]=lo,hi
    elif k in ADV:
        pattern="[a-z]" if "letters" in k else "[0-9]" if "digits" in k else "[a-z0-9_]"
        v=v.lower()
        if not re.fullmatch(pattern+("{1}" if k in {"first","last"} else "{1,32}"),v):
            raise ValueError(bad)
        f[k]="".join(dict.fromkeys(v))
    else:
        raise ValueError(bad)

def result_rows(names,avail=None):
    for name in names:
        idx=color_index(name)
        yield {"username":name,"color":colorname(idx),"index":idx,"length":len(name),
               "hash":java_hash(name),"score":engine.score(name),"status":(avail or {}).get(name,"unchecked"),
               "telegram":telegram_url(name),"fragment":fragment_url(name)}

def export(names,fmt,avail=None):
    if fmt=="txt":
        return ("\n".join("@"+x for x in names)+"\n").encode()
    records=list(result_rows(names,avail))
    if fmt=="json":
        return json.dumps(records,ensure_ascii=False,indent=2).encode()
    if fmt!="csv" or not records:
        raise ValueError(fmt)
    out=io.StringIO(newline="")
    writer=csv.DictWriter(out,fieldnames=records[0].keys())
    writer.writeheader()
    writer.writerows(records)
    return out.getvalue().encode("utf-8-sig")



def tri_button(f,k,t):
    v=f[k]
    return btn({0:"",-1:"− ",1:"+ "}[v]+t(*TRI[k]),"tri:"+k,
               {-1:"danger",0:None,1:"success"}[v])

def metrics(p,t):
    elapsed=float(p.get("elapsed") or 0)
    checked=int(p.get("checked") or 0)
    found=p.get("found",len(p.get("names",[])))
    speed=checked/elapsed if elapsed>0 else 0
    if p.get("cached"):
        return t("Из кеша","Cached")
    a=t("Проверено","Checked")+f": {checked:,}  ·  "+t("Найдено","Found")+f": {found}"
    a+=f"\n{speed:,.0f} "+t("комб./с","checks/s")+f"  ·  {elapsed:.2f} "+t("с","s")
    total=p.get("total")
    if total and int(total)>0:
        n=int(p.get("cursor") or checked)
        a+=f"  ·  {min(n/total*100,100):.1f}%"
        if speed and n<total and p.get("status") in (None,"running"):
            remaining=(total-n)/speed
            a+=t("\nДо конца перебора ≈ ","\nTo exhaustion ≈ ")
            a+=(f"{remaining:,.0f} "+t("с","s") if remaining<=86400 else f"{remaining/86400:.2g} "+t("дн.","days"))
    return a

def advanced_value(f,k):
    if k.endswith("_count"):
        n=k.split("_")[0]
        return str(f["min_"+n])+"–"+str(f["max_"+n])
    v=f[k]
    return ", ".join(v) if isinstance(v,list) else v

PAGE=4

def screen(s,view,store,uid,admin=False):
    """Return media section, HTML caption, inline keyboard and optional media data."""
    t=tr(s)
    f=s["filters"]
    home=btn(t("‹ Меню","‹ Menu"),"home")
    back=btn(t("‹ К поиску","‹ Search"),"filters")
    reset=btn(t("Сбросить","Reset"),"reset","danger")
    ok=btn(t("Готово","Done"),"filters","success")
    names=s.get("names") or []
    cols=f["colors"]
    colors=", ".join(colorname(i) for i in cols) or t("Любой","Any")
    position=t(*POSITIONS[f["position"]])+(" "+str(f["pos"]) if f["position"]=="at" else "")
    if view in {"home","welcome"}:
        a=t("Подбери имя по цвету или проверь своё. Для быстрого старта попробуй готовую подборку.",
            "Find a name by color or check your own. Try a curated preset to get started.")
        lines=[[btn(t("🔎  Поиск юзернеймов","🔎  Find usernames"),"filters","primary")],
               [btn(t("Проверить цвет","Check color"),"ask:check"),btn(t("⚡ Быстрый старт","⚡ Quick picks"),"quick")],
               [btn(t("Избранное","Favorites"),"favorites"),btn(t("История","History"),"history")],
               [btn(t("Настройки","Settings"),"settings"),btn(t("О боте","About"),"info")]]
        if s.get("source"):
            lines.insert(2,[btn(t("Последняя выдача","Last results"),"results")])
        if admin:
            lines.append([btn(t("Управление","Admin"),"adm:home")])
        return view,"<b>NameLume</b>\n"+a,keyboard(lines),None
    if view=="filters":
        words=" · ".join(f["words"]) or "—"
        banned=", ".join(f["exclude"]) or "—"
        flags=" · ".join(("+" if f[k]>0 else "−")+t(*TRI[k]) for k in TRI if f[k])
        a=["<b>"+t("Поиск имён","Name finder")+"</b>  ·  "+t(*MODES[f["mode"]]),
           t("Цвет","Color")+": "+colors,
           t("Длина","Length")+": "+spec(f)+"   ·   "+t("Результатов","Limit")+": "+str(f["limit"]),
           t("Слова","Words")+": "+esc(short(words,55))+"  ·  "+position,
           t("Исключить","Exclude")+": "+esc(short(banned,40)),
           t("Маска","Mask")+": <code>"+esc(f["mask"] or "—")+"</code>"]
        if f.get("preset"):
            a.append(t("Пресет","Preset")+": "+PRESETS.get(f["preset"],esc(f["preset"])))
        if f["mode"]=="dictionary":
            a.append(t("Словарь","Dictionary")+": "+t(*DICTS[f["dictionary"]]))
        if flags:
            a.append(flags)
        adv=[t(*ADV[k])+": "+short(advanced_value(f,k),14) for k in ADV
             if k!="exclude" and advanced_value(f,k)!=advanced_value(engine.defaults(),k)]
        if adv:
            a.append(esc(" · ".join(adv)))
        lines=[[btn(t("Цвета","Colors")+f" · {len(cols)}/3","colors"),btn(t("Длина","Length")+" · "+spec(f),"length")],
               [btn(t("Слова","Words")+" · "+short(words,8),"words"),btn(position,"position")],
               [tri_button(f,k,t) for k in ("digits","underscore")],
               [btn(t("Ещё условия","More rules"),"tri"),btn(t("Маска","Mask"),"ask:mask")],
               [btn(t("Фильтры","Filters"),"advanced"),btn(t("Выдать","Limit")+f' · {f["limit"]}',"limit")],
               [btn(t("Режим поиска","Mode"),"modes"),btn(t("Пресеты","Presets"),"presets")],
               [btn(t("Начать поиск","Start search"),"run","success")],
               [btn(t("Сохранить пресет","Save preset"),"ask:save"),reset],[home]]
        return "search","\n".join(a),keyboard(lines),None
    if view=="colors":
        a=t("Цвета","Colors")+f"  ·  {len(cols)}/3\n{colors}"
        if not COLOR_VERIFIED:
            a+=t("\nРасчётная палитра, возможны отличия.","\nEstimated palette; colors may differ.")
        buttons=[btn(("✓ " if i in cols else "")+f"{i:02}. "+colorname(i),"color:"+str(i),
                     "success" if i in cols else None) for i in range(len(COLORS))]
        lines=rows(buttons)+[[btn(t("Любой цвет","Any color"),"anycolor"),btn(t("Очистить","Clear"),"nocolor","danger")],[ok]]
        return "palette",a,keyboard(lines),cols
    if view=="length":
        a=t("Длина","Length")+" · "+spec(f)+"\n"+t("4 символа: только коллекционные имена. Обычно 5–32.","4 characters: collectibles only. Standard names use 5–32.")
        lines=rows([btn(str(n),"length:"+str(n)) for n in (4,5,6,7,8,10,12)],4)+[
            [btn(t("Ровно","Exact"),"ask:exact"),btn(t("Диапазон","Range"),"ask:range")],
            [btn(t("Минимум","Minimum"),"ask:minimum"),btn(t("Максимум","Maximum"),"ask:maximum")]]
    elif view=="limit":
        a=t("Сколько показать?","How many results?")
        lines=rows([btn(str(n),"limit:"+str(n)) for n in (10,25,50,100,500)],3)+[[btn(t("Своё число","Custom"),"ask:limit")]]
    elif view=="words":
        a=t("Все обязательны","Require all")+": "+esc(", ".join(f["words"]) or "—")+"\n"+t("Запрещены","Exclude")+": "+esc(", ".join(f["exclude"]) or "—")
        lines=[[btn(t("Добавить слова","Set terms"),"ask:words"),btn(t("Исключить","Exclude"),"ask:exclude")],
               [btn(t("Расположение","Position")+" · "+position,"position")],
               [btn(t("Очистить слова","Clear terms"),"clearwords","danger")]]
    elif view=="position":
        a=position+"\n"+t("Для центра допустима разница слева и справа в один символ.","The two sides of a centered term differ by at most one character.")
        lines=rows([btn(t(*pair),"ask:pos" if k=="at" else "pos:"+k,"primary" if f["position"]==k else None) for k,pair in POSITIONS.items()])
    elif view=="tri":
        a=t("Нажимай, чтобы переключить:\nбез знака — неважно, − запрет, + обязательно.","Tap to cycle:\nno sign = optional, − exclude, + require.")
        lines=rows([tri_button(f,k,t) for k in TRI])
    elif view=="advanced":
        a=t("Точные ограничения","Advanced filters")+"\n"+"\n".join(t(*v)+": "+esc(short(advanced_value(f,k) or "—",40)) for k,v in ADV.items())
        lines=rows([btn(t(*v),"ask:"+k) for k,v in ADV.items()])
    elif view in {"modes","dictionaries"}:
        mapping,prefix=(MODES,"mode:") if view=="modes" else (DICTS,"dict:")
        a=t("Способ поиска","Search method") if view=="modes" else t("Выбери словарь","Select dictionary")
        lines=rows([btn(t(*label),prefix+k,"primary" if f["mode" if view=="modes" else "dictionary"]==k else None) for k,label in mapping.items()])
    elif view in {"quick","presets"}:
        a=t("Быстрая генерация · выбери подборку. Поиск запустится сразу.","Quick generation · select a preset to start.") if view=="quick" else t("Пресет заменит текущие условия.","A preset replaces current filters.")
        lines=rows([btn(v,("quick:" if view=="quick" else "preset:")+k) for k,v in PRESETS.items()])
        lines+=[[btn(t("Мои пресеты","My presets"),"saved","primary")]]
        if view=="quick":
            return "quick",a,keyboard([[btn(t("10 случайных","10 random names"),"quick:random","success")]]+lines+[[home]]),None

    elif view=="saved":
        records=store.presets(uid)
        a=t("Мои пресеты","My presets")+f" · {len(records)}"
        pages=max(1,(len(records)+7)//8)
        offset=min(s.get("presets_page",0),pages-1)
        p=8*offset
        lines=[[btn(short(rec["name"],18),"load:"+str(i)),btn(t("Имя","Rename"),"rename:"+str(i)),
                btn("×","drop:"+str(i),"danger")] for i,rec in enumerate(records[p:p+8],start=p)]
        if pages>1:
            lines+=[[btn("‹","savedpage:"+str((offset-1)%pages)),btn(f"{offset+1} / {pages}","noop"),btn("›","savedpage:"+str((offset+1)%pages))]]
    elif view=="history":
        records=store.history(uid,20)
        a=t("Последние 20 запросов. Нажми, чтобы посмотреть или повторить.","Last 20 searches. Tap to view or repeat.")
        lines=[]
        for rec in records:
            q=rec["filters"]
            tag=short(" · ".join(q["words"]) or q["mask"] or q.get("preset") or t(*MODES[q["mode"]]),14)
            lines.append([btn(f'{tag}   ·   {spec(q)}   ·   {len(rec["names"])}',"history:"+str(rec["id"]))])
        if records:
            lines.append([btn(t("Очистить историю","Clear history"),"clearhistory","danger")])
        else:
            a=t("Поисков пока нет.","No searches yet.")
        return "history",a,keyboard(lines+[[back,home]]),None
    elif view=="clearhistory":
        a=t("Удалить историю запросов? Избранное сохранится.","Delete search history? Favorites will remain.")
        lines=[[btn(t("Удалить","Delete"),"confirmhistory","danger"),btn(t("Отмена","Cancel"),"history")]]
        return "history",a,keyboard(lines),None
    elif view=="settings":
        label=lambda k:"✓ " if s.get(k) else "○ "
        lines=[[btn("Русский","lang:ru","primary" if s["lang"]=="ru" else None),
                btn("English","lang:en","primary" if s["lang"]=="en" else None)],
               [btn(label("hash")+t("Показывать хеш","Show hash"),"switch:hash"),
                btn(label("score")+t("Оценка","Score"),"switch:score")],
               [btn(label("cards")+t("Карточки","Cards"),"switch:cards"),
                btn(label("notifications")+t("Рассылка","Updates"),"switch:notifications")],[home]]
        return "settings",t("Оценка по шкале 0–100 ориентировочная и не отражает рыночную стоимость.",
                            "The 0–100 score is a heuristic, not a market valuation."),keyboard(lines),None
    elif view=="info":
        a=t("Имена генерируются локально. Цвет рассчитывается по прогнозной палитре из 19 оттенков, а не запрашивается у Telegram. Совпадение не гарантировано.\n\nПроверка по кнопке видит только публичные каналы и группы. «Не удалось определить» не значит «свободно». Цены и аукционы смотри на Fragment.\n\nСохраняются настройки, последняя выдача, история и избранное.",
            "Names are generated locally. Colors are predictions using a 19-color palette, not a Telegram lookup. Matches are not guaranteed.\n\nManual lookup can only identify public channels and groups. Unknown does not mean available. Check Fragment for prices and auctions.\n\nSettings, last results, history and favorites are saved.")
        return "info","<b>NameLume</b>\n"+a,keyboard([[home]]),None
    elif view=="input":
        key=s["pending"]
        lines=[]
        if key in {*ADV,"words","mask"}:
            lines.append([btn(t("Снять условие","Remove filter"),"remove:"+key,"danger")])
        if key=="check":
            return "check",input_help(key,t),keyboard([[home]]),None
        return "search",input_help(key,t),keyboard(lines+[[back,home]]),None
    elif view=="running":
        a=t("Поиск юзернеймов","Finding usernames")
        a+="\n"+(metrics(s["stats"],t) if s.get("stats") else t("Ожидание воркера…","Waiting for a worker…"))
        return "search",a,keyboard([[btn(t("Остановить","Stop search"),"stop","danger")]]),None
    elif view=="export":
        return "search",t("Формат файла","File format"),keyboard([
            [btn(k.upper(),"send:"+k) for k in ("txt","csv","json")],[btn(t("‹ Результаты","‹ Results"),"results")]]),None
    elif view=="detail":
        name=s["name"]
        rec=next(result_rows([name]))
        a=[f'<b>@{name}</b>',t("Цвет","Color")+f' · {rec["color"]}   /   #{rec["index"]}',
           t("Длина","Length")+f' · {len(name)}',s.get("avail",{}).get(name,t("Не проверен","Unchecked"))]
        if s.get("hash"):
            a.append(f'<code>hashCode = {rec["hash"]}</code>')
        if s.get("score"):
            a.append(t("Оценка (не цена)","Score (not a price)")+f' · {rec["score"]}/100')
        if not COLOR_VERIFIED:
            a.append(t("Цвет прогнозный.","Predicted color."))
        fav=name in store.favorites(uid)
        lines=[[btn("Telegram",url=rec["telegram"]),btn("Fragment",url=rec["fragment"])],
               [btn(t("Проверить доступность","Check availability"),"lookup","primary")],
               [btn(t("Убрать из избранного","Remove favorite") if fav else t("В избранное","Save favorite"),"fav","danger" if fav else "success")],
               [btn(t("‹ Результаты","‹ Results"),"results"),home]]
        return "card","\n".join(a),keyboard(lines),name
    elif view=="results":
        src=s.get("source","search")
        pages=max(1,(len(names)+PAGE-1)//PAGE)
        p=min(max(0,s.get("page",0)),pages-1)
        subset=names[p*PAGE:(p+1)*PAGE]
        heading={"favorites":t("Избранное","Favorites"),"check":t("Проверка цвета","Color check")}.get(src,t("Результаты","Results"))
        a=[f"<b>{heading}</b> · {len(names)}"]
        if s.get("stats"):
            stat=s["stats"]
            a.append(metrics(stat,t))
            status={"timeout":t("Лимит времени","Timed out"),"cancelled":t("Поиск остановлен","Stopped"),
                    "done":t("Перебор завершён","Exhausted")}.get(stat.get("status"))
            if status:
                a.append(status)
        if not subset:
            a.append(t("Пока пусто.","Nothing here yet."))
        lines=[]
        if subset:
            if not COLOR_VERIFIED:
                a.append(t("Цвета прогнозные","Predicted colors"))
            for rec in result_rows(subset,s.get("avail")):
                n=rec["username"]
                value=f'<a href="{rec["telegram"]}">@{n}</a>  ·  {rec["color"]} #{rec["index"]}  ·  {len(n)}  ·  <a href="{rec["fragment"]}">Fragment</a>'
                if s.get("hash"):
                    value+=f'  ·  {rec["hash"]}'
                if s.get("score"):
                    value+=f'  ·  {rec["score"]}/100'
                if rec["status"]!="unchecked":
                    value+=" · "+esc(short(rec["status"],35))
                a.append(value)
            a.append(t("Нажми имя ниже для проверки и избранного.","Tap a name below to check or save."))
            lines+=rows([btn("@"+short(x,16),"detail:"+str(p*PAGE+i)) for i,x in enumerate(subset)])
            if pages>1:
                lines+=[[btn("‹","page:"+str((p-1)%pages)),btn(f"{p+1} / {pages}","noop"),btn("›","page:"+str((p+1)%pages))]]
            sortnames={"default":t("Порядок","Original"),"score":t("Оценка","Score"),"length":t("Длина","Length"),
                       "color":t("Цвет","Color"),"name":"A–Z"}
            lines.append([btn(t("Список","List") if s.get("cards") else t("Карточки","Cards"),"view"),
                          btn("↕ "+sortnames[s.get("order","default")],"sort"),btn(t("Экспорт","Export"),"export")])
        if src in {"search","history"}:
            task=[btn(t("Ещё раз","Repeat"),"repeat")]
            if s.get("resume") and len(names)<2500:
                task.insert(0,btn(t("Продолжить","Continue"),"continue","success"))
            lines.append(task)
        if src=="check":
            lines.append([btn(t("Другие имена","Other names"),"ask:check")])
        lines.append([back,home])
        if s.get("cards") and subset:
            return "cards","\n".join(a),keyboard(lines),subset
        return ("search" if src=="history" else src),"\n".join(a),keyboard(lines),None
    else:
        raise ValueError("Invalid screen")
    return "search",a,keyboard(lines+[[back,home]]),None

