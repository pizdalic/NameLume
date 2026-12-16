"""Local tests of all RU/EN screens and input handling. No API session."""
import asyncio
import csv
import html
import io
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import bot
import engine
import ui
from storage import Store


@pytest.mark.parametrize("lang",["ru","en"])
def test_all_screens(lang):
    db=Store(":memory:")
    s=db.touch(1,lang)
    opts=engine.defaults()
    q=["abcde","snowy","gamer","t1000"]
    s.update(filters=opts,score=True,hash=True,name=q[0],notifications=True)
    job=db.start_search(1,opts)
    result={"cursor":17,"names":q,"status":"timeout","checked":17,
            "elapsed":1.5,"total":10**38}
    db.checkpoint(job,result,True)
    bot.show_list(s,q,"search",result)
    for i in range(25):
        db.preset_save(1,str(i),opts)
    try:
        for key in ["check","save","rename","words","pos","limit","exact","minimum",
                    "maximum","range","mask",*ui.ADV]:
            s["pending"]=key
            assert ui.screen(s,"input",db,1)[1]
        for view in ("home welcome filters colors length limit words position tri advanced modes "
                     "dictionaries quick presets saved history clearhistory settings info running "
                     "export detail results").split():
            section,caption,kb,arg=ui.screen(s,view,db,1,admin=True)
            assert section
            assert 0<len(html.unescape(re.sub("<[^>]+>","",caption)))<=1024
            assert sum(map(len,kb.inline_keyboard))<=100
            for row in kb.inline_keyboard:
                assert 1<=len(row)<=8
                for b in row:
                    assert b.text
                    assert (bool(b.url) != bool(b.callback_data))
                    if b.callback_data:
                        assert len(b.callback_data.encode())<=64
        s.update(cards=True)
        assert ui.screen(s,"results",db,1)[0]=="cards"
        assert set(ui.PRESETS)==set(engine.PRESETS)
        assert set(ui.DICTS)==set(engine.DICTIONARIES)
        assert set(ui.MODES)==set(engine.MODES)
    finally:
        db.close()


@pytest.mark.parametrize("k,value",[
    ("range","8-4"),("minimum","3"),("maximum","33"),("exact",""),
    ("limit","501"),("pos","0"),("words","snowy <b>"),("allow_letters","3"),
    ("deny_digits","x"),("mask","\\DD"),("mask","snowy\\"),("first","ab"),
    ("last","<"),("unique_count","0-3"),("digits_count","2-1"),
    ("us_count","3-33"),("exclude","a b c d e f g"),
])
def test_bad_input(k,value):
    with pytest.raises(ValueError):
        ui.apply_input(engine.defaults(),k,value,"ru")


def test_input_path():
    opts=engine.defaults()
    for k,value in [
        ("mask",r"\L\D\C\V\L"),("limit","100"),("range","5–7"),
        ("words","ld ld"),("exclude","00"),("unique_count","3-5"),
        ("allow_letters","LDVC"),("deny_digits","89"),("digits_count","0"),
        ("us_count","0"),("first","l"),("last","L"),("pos","1"),
    ]:
        ui.apply_input(opts,k,value,"en")
    assert engine.search(opts)["names"]==["ldcvl"]


def test_exports_and_uploads():
    names=bot.user_text("@snowy  SnoWy, @AX56 ; abcdef",{})
    assert names==["snowy","ax56","abcdef"]
    with pytest.raises(ValueError):
        bot.user_text("name "*501,{})
    with pytest.raises(ValueError):
        bot.user_text("@snowy, abc!",{})
    assert ui.export(names,"txt").decode()=="@snowy\n@ax56\n@abcdef\n"
    records=json.loads(ui.export(names,"json",{"snowy":"Unknown"}))
    assert records[0]["status"]=="Unknown"
    table=csv.DictReader(io.StringIO(ui.export(names,"csv").decode("utf-8-sig")))
    assert [r["username"] for r in table]==names

    async def workflow():
        network=SimpleNamespace(download=AsyncMock(return_value=io.BytesIO(b"snowy\nax56")))
        doc=SimpleNamespace(file_name="names.TXT",file_size=10)
        m=SimpleNamespace(document=doc)
        assert await bot.get_input(m,network,{})=="snowy\nax56"
        for size in (None,0,65537):
            doc.file_size=size
            with pytest.raises(ValueError):
                await bot.get_input(m,network,{})
        assert network.download.await_count==1
    asyncio.run(workflow())


def test_settings_presets_results_and_resumption():
    async def workflow():
        db=Store(":memory:")
        s=db.touch(17)
        s.update(filters=engine.defaults(),pending="save")
        original=["alpha","bravo","echo","delta","foxtrot"]
        names=["omega","delta"]
        fake=SimpleNamespace(run=AsyncMock(return_value={
            "names":names,"checked":17,"elapsed":1.0,"status":"done","cursor":22
        }))
        app=bot.App(db,fake,set())
        app.paint=AsyncMock()
        async def hit(key):
            return await app.click(key,17,s,None)
        try:
            event=SimpleNamespace(from_user=SimpleNamespace(id=17),text="first",document=None)
            assert await app.on_text(event,None,s)=="saved"
            assert await hit("rename:0")=="input"
            event.text="second"
            await app.on_text(event,None,s)
            assert db.presets(17)[0]["name"]=="second"
            await hit("load:0")
            await hit("drop:0")
            assert not db.presets(17)
            await hit("lang:en")
            await hit("switch:score")
            assert s["score"] and s["lang"]=="en"
            bot.show_list(s,original,"search",{"status":"limit","cursor":5})
            assert s["resume"]
            s["last_filters"]=s["filters"].copy()
            await hit("page:1")
            await hit("detail:4")
            await hit("fav")
            assert db.favorites(17)==["foxtrot"]
            for _ in range(5):
                await hit("sort")
            assert s["names"]==original
            assert await hit("continue")=="results"
            assert fake.run.await_args.kwargs["cursor"]==5
            assert s["names"]==original+["omega"]
            assert not s["resume"]
        finally:
            db.close()
    asyncio.run(workflow())

