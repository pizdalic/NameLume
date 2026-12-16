"""Private admin screens. Recheck permissions even after the Telegram router's gate."""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import time
from pathlib import Path

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from colors import COLORS


def _cpu():
    parts = Path("/proc/stat").read_text().splitlines()[0].split()[1:9]
    ticks = list(map(int, parts))
    return sum(ticks), sum(ticks[3:5])


async def _load():
    """Host-wide Linux metrics. Never substitute zero for unavailable data."""
    try:
        start, idle = _cpu()
        await asyncio.sleep(.10)
        end, rest = _cpu()
        memory = {k: int(v.strip().split()[0]) for k, v in
                  (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())}
        cpu = round(100 * (1 - (rest - idle) / (end - start)), 1)
        ram = round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1)
        return {"host_cpu_pct": cpu, "host_ram_pct": ram}
    except (OSError, KeyError, ValueError, IndexError, ZeroDivisionError):
        return {"host_cpu_pct": None, "host_ram_pct": None}


def _btn(label, data, style=None):
    if os.getenv("BUTTON_STYLES") == "0":
        style = None
    return InlineKeyboardButton(text=label, callback_data=data, **({"style": style} if style else {}))


async def _broadcast(bot, store, owner, body, lang):
    delivered = failed = 0
    for target in store.recipients():
        if owner not in store.admin_ids:
            return
        if not store.subscribed(target):
            continue
        for attempt in range(2):
            try:
                await bot.send_message(target, body, parse_mode=None)
                delivered += 1
                break
            except TelegramRetryAfter as exc:
                await asyncio.sleep(max(1, int(exc.retry_after)) + 1)
                if attempt:
                    failed += 1
            except TelegramForbiddenError:
                store.save(target, notifications=False)
                failed += 1
                break
            except Exception as exc:
                store.log_error(exc)
                failed += 1
                break
        await asyncio.sleep(.10)
    if owner in store.admin_ids:
        report = ("Доставлено: {} · Ошибок: {}" if lang == "ru" else "Delivered: {} · Failed: {}")
        await bot.send_message(owner, report.format(delivered, failed), parse_mode=None)


async def admin(action, user_id, bot, store, jobs, text=None, lang="ru"):
    """Handle a private adm:* callback or text submitted for the current adm:* prompt.

    Return PLAIN text (Telegram escaping is the router's job) plus the keyboard.
    No untrusted identifiers are interpolated into SQL or loaded as executable code.
    """
    def tr(ru, en):
        return ru if lang == "ru" else en

    if user_id not in store.admin_ids or not action.startswith("adm:"):
        return tr("Нет доступа.", "Access denied."), None
    state = store.touch(user_id)
    if text is not None and state.get("pending") != action:
        return tr("Запрос устарел. Открой /admin.", "Expired. Open /admin."), None
    store.save(user_id, pending=None, broadcast_draft=None)
    name = action[4:]
    back = [_btn(tr("‹ Панель", "‹ Admin"), "adm:home")]
    cancel = [_btn(tr("Отмена", "Cancel"), "adm:home")]

    def page(body, lines=None):
        return body, InlineKeyboardMarkup(inline_keyboard=lines or [back])

    timeout = int(store.setting("timeout", 8))
    cap = int(store.setting("max_results", 500))
    maintenance = bool(store.setting("maintenance", False))
    if name in ("home", "export"):
        stats = {**store.stats(), **await _load(), "running": len(jobs.running()),
                 "queued": len(jobs.active()) - len(jobs.running()), "timeout_s": timeout,
                 "max_results": cap, "maintenance": maintenance}
        if name == "export":
            report = json.dumps(stats, ensure_ascii=False, indent=2).encode()
            await bot.send_document(user_id, BufferedInputFile(report, filename="namelume-stats.json"))
        colors = ", ".join(f"{COLORS[int(i)].name}: {n}" for i, n in stats["top_colors"].items())
        filters = ", ".join(f"{k}: {v}" for k, v in stats["top_filters"].items())
        cpu = stats["host_cpu_pct"]
        ram = stats["host_ram_pct"]
        lines = [
            "NameLume  /  " + tr("Управление", "Admin"),
            tr("Пользователи", "Users") + f": {stats['users']} · 24h: {stats['active_24h']}",
            tr("В блоке", "Blocked") + f": {stats['blocked']}",
            tr("Поисков", "Searches") + f": {stats['searches']}",
            tr("Средняя скорость", "Mean speed") + ": " +
            (str(stats["avg_speed"]) + tr(" комб./с", " checks/s") if stats["avg_speed"] is not None else "—"),
            tr("В работе / очередь", "Running / queued") + f": {stats['running']} / {stats['queued']}",
            tr("Лимиты", "Limits") + f": {timeout} " + tr("с", "s") + f" · {cap}",
            tr("Хост", "Host") + ": " + (f"CPU {cpu}% · RAM {ram}%" if cpu is not None else "—"),
            tr("Цвета", "Colors") + ": " + (colors or "—"),
            tr("Фильтры", "Filters") + ": " + (filters or "—"),
            tr("Техработы", "Maintenance") + ": " + ("ON" if maintenance else "OFF"),
        ]
        return page("\n".join(lines), [
            [_btn(tr("Задачи", "Jobs"), "adm:jobs"), _btn(tr("Лимиты", "Limits"), "adm:limits")],
            [_btn(tr("Заблокировать", "Block"), "adm:block", "danger"),
             _btn(tr("Разблокировать", "Unblock"), "adm:unblock")],
            [_btn(tr("Ошибки", "Errors"), "adm:errors"), _btn(tr("Статистика ↓", "Stats ↓"), "adm:export")],
            [_btn(tr("Рассылка", "Broadcast"), "adm:broadcast"),
             _btn(tr("Техработы", "Maintenance") + (" OFF" if maintenance else " ON"),
                  "adm:online" if maintenance else "adm:offline", "success" if maintenance else "danger")],
            [_btn(tr("‹ Меню", "‹ Menu"), "home"), _btn(tr("Обновить", "Refresh"), "adm:home")],
        ])
    if name in ("online", "offline"):
        store.set_setting("maintenance", name == "offline")
        return page(tr("Техработы", "Maintenance") + ": " + ("ON" if name == "offline" else "OFF"))
    if name == "errors":
        latest = store.errors(8)
        return page("\n".join(latest) if latest else tr("Нет ошибок.", "No errors."))
    if name == "jobs":
        running = set(jobs.running())
        controls = [[_btn(("CPU · " if u in running else "Q · ") + str(u) + " ×", "adm:stop:" + str(u),
                          "danger")] for u in jobs.active()]
        return page(tr("Нажми ID для остановки. Q = очередь.", "Tap an ID to stop it. Q = queued.")
                    if controls else tr("Нет активных задач.", "No active tasks."), controls + [back])
    if re.fullmatch(r"stop:[1-9][0-9]{0,17}", name):
        stopped = jobs.cancel(int(name[5:]))
        return page(tr("Остановка запрошена.", "Stop requested.") if stopped
                    else tr("Уже завершено.", "Already finished."))
    if name == "limits":
        return page(tr("Ограничения новых задач", "Limits for new jobs"), [
            [_btn(tr("Время", "Time") + f" · {timeout}", "adm:timeout"),
             _btn(tr("Результаты", "Results") + f" · {cap}", "adm:max_results")], back])
    prompts = {
        "timeout": tr("Таймаут в секундах: 1–60.", "Timeout in seconds: 1–60."),
        "max_results": tr("Лимит за один поиск: 1–500.", "Results per search: 1–500."),
        "block": tr("Пришли Telegram ID для блокировки.", "Send the Telegram ID to block."),
        "unblock": tr("Пришли Telegram ID для разблокировки.", "Send the Telegram ID to unblock."),
        "broadcast": tr("Текст уведомления, 1–400 знаков. Далее предпросмотр.",
                        "Announcement, 1–400 characters. Preview before sending."),
    }
    if name in prompts and text is None:
        store.save(user_id, pending=action)
        return page(prompts[name], [cancel])
    if name in ("timeout", "max_results"):
        value = (text or "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,2}", value) or int(value) > (60 if name == "timeout" else 500):
            return page(prompts[name], [[_btn(tr("Ещё раз", "Retry"), action)], back])
        store.set_setting(name, int(value))
        return page(tr("Новый лимит: ", "New limit: ") + value)
    if name in ("block", "unblock"):
        value = (text or "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,17}", value) or int(value) in store.admin_ids:
            return page(tr("Неверный ID или это администратор.", "Invalid ID or protected administrator."))
        target = int(value)
        if not store.block(target, name == "block"):
            return page(tr("Пользователь не найден.", "User not found."))
        if name == "block":
            jobs.cancel(target)
        return page(tr("Готово: ", "Updated: ") + value)
    if name == "broadcast":
        body = (text or "").strip()
        if not 1 <= len(body) <= 400:
            return page(prompts[name], [[_btn(tr("Ещё раз", "Retry"), action)], back])
        nonce = secrets.token_hex(8)
        store.save(user_id, broadcast_draft={"text": body, "nonce": nonce, "expires": time.time() + 300})
        return page(tr("Получателей сейчас: ", "Current recipients: ") + str(len(store.recipients())) +
                    "\n\n" + body, [[_btn(tr("Отправить", "Send"), "adm:send:" + nonce, "success")], cancel])
    if name.startswith("send:"):
        draft = state.get("broadcast_draft") or {}
        if draft.get("nonce") != name[5:] or draft.get("expires", 0) <= time.time():
            return page(tr("Подтверждение устарело.", "Confirmation expired."))
        if not store.allowed(user_id, "announcement", 1, 60):
            return page(tr("Не чаще одной рассылки в минуту.", "One broadcast per minute."))
        started = jobs.background("broadcast", lambda: _broadcast(bot, store, user_id, draft["text"], lang))
        return page(tr("Рассылка запущена.", "Broadcast started.") if started else
                    tr("Уже выполняется другая рассылка.", "Another broadcast is in progress."))
    return page(tr("Открой /admin.", "Open /admin."))
