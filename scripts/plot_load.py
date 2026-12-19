"""Render the brief and charts from a single load run, without rerunning inference."""

import csv
import os
import platform
import subprocess
from pathlib import Path

import matplotlib
import psutil

matplotlib.use("Agg")
import matplotlib.pyplot as plt

folder = Path(__file__).resolve().parents[1] / os.environ.get("LOAD_OUT", "reports/load")


def read(filename):
    path = folder / filename
    if not path.is_file():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


data = read("results.csv")
before = read("baseline.csv")
groups = {k: [r for r in data if r["profile"] == k] for k in ["chat", "call", "face", "full"]}
full, chat = groups["full"], groups["chat"]
names = {"chat": "Чат", "call": "Видеозвонок", "face": "Звонок и трекинг", "full": "Все функции"}


def values(rows, key):
    return [float(r[key]) for r in rows]


def capacity(rows):
    return max((int(r["rooms"]) for r in rows if r["passed"] == "1"), default=0)


# Compare speech under identical room counts across the two recorded runs.
comparison = folder.name == "turbo" and (folder.parent / "load/results.csv").is_file()
if comparison:
    before = [r for r in read("../load/results.csv") if r["profile"] == "full"]
engine = "Whisper small (CPU, int8)" if folder.name == "load" else "локальный Whisper"
if (folder / "engine.txt").is_file():
    engine = (folder / "engine.txt").read_text().strip()

ink = "#172c3c"
mute = "#506777"
green = "#087e73"
blue = "#405bc7"
red = "#cf4759"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": ink,
        "axes.labelcolor": mute,
        "xtick.color": mute,
        "ytick.color": mute,
        "axes.titlecolor": ink,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.edgecolor": "#c6d3db",
        "axes.axisbelow": True,
    }
)
fig, axes = plt.subplots(2, 2, figsize=(13.8, 8.5))
fig.patch.set_facecolor("#f6f9fb")
fig.subplots_adjust(top=0.805, bottom=0.115, left=0.073, right=0.965, wspace=0.19, hspace=0.61)
fig.text(0.053, 0.932, "Связь   /   Нагрузка на одном Mac", fontsize=21, weight="bold")
fig.text(
    0.054,
    0.886,
    "В каждой комнате два участника. Браузеры, сервер, Whisper и Ollama работают на одном компьютере.",
    color=mute,
    fontsize=11,
)


def style(ax, title):
    ax.set_facecolor("#f6f9fb")
    ax.tick_params(length=0, pad=7)
    ax.grid(axis="y", color="#d9e3eb", linewidth=0.8)
    ax.set_title(title, loc="left", pad=13, fontsize=13, weight="bold")
    ax.set_xlabel("Одновременные комнаты", labelpad=7)
    ax.set_ylim(bottom=0)


def line(ax, rows, key, color, label, labels=False):
    x = values(rows, "rooms")
    y = values(rows, key)
    ax.plot(x, y, "o-", color=color, markersize=7, linewidth=2.4, label=label)
    if labels:
        for i, j in zip(x, y):
            ax.annotate(
                f"{j:g}".replace(".", ","),
                (i, j),
                xytext=(
                    0,
                    9 if comparison and j > 10 else -17 if comparison else 13 if i == 1 else -17,
                ),
                textcoords="offset points",
                ha="center",
                color=color,
                weight="bold",
                fontsize=10,
            )
    ax.set_xticks(sorted(set(x)))
    ax.margins(x=0.08, y=0.3)


a, b, c, d = axes.flat
if before:
    line(a, before, "speech_p95_s", "#97a9ba", "Whisper small" if comparison else "До оптимизации")
line(a, full, "speech_p95_s", green, engine if comparison else "Рабочая версия", True)
a.axhline(10, ls="--", linewidth=1.3, color=red)
a.text(0.02, 10.6, "Порог 10 с", color=red, transform=a.get_yaxis_transform(), fontsize=9)
a.legend(loc="upper left", frameon=False, fontsize=9)
style(a, "Задержка транскрипта, p95 в секундах")
x = values(full, "rooms")
heights = [100 * int(r["rows"]) / int(r["expected"]) for r in full]
b.bar(x, heights, width=0.58, color=[green if int(r["passed"]) else red for r in full])
for i, r, v in zip(x, full, heights):
    b.text(i, v + 4, f"{r['rows']} из {r['expected']}", ha="center", weight="bold")
b.set_xticks(x)
b.set_ylim(0, 123)
style(b, "Реплики у врача к концу замера, %")
if comparison and before:
    line(c, before, "cpu_pct", "#97a9ba", "Все функции со small")
for k, col in [("call", "#b57a23"), ("face", blue), ("full", green)]:
    if groups[k]:
        line(
            c,
            groups[k],
            "cpu_pct",
            col,
            "Все функции с Turbo" if comparison and k == "full" else names[k],
        )
c.set_xticks(sorted(set(int(r["rooms"]) for r in data if r["profile"] != "chat")))
c.set_ylim(0, 108)
c.legend(frameon=False, fontsize=9, loc="upper left")
style(c, "Средняя загрузка CPU всей системы, %")
if chat:
    idx = range(len(chat))
    y = values(chat, "chat_p95_ms")
    d.bar(idx, y, width=0.6, color=blue)
    d.set_xticks(list(idx), [r["rooms"] for r in chat])
    for i, j in enumerate(y):
        d.annotate(
            f"{j:g}".replace(".", ","),
            (i, j),
            xytext=(0, 7),
            textcoords="offset points",
            ha="center",
            weight="bold",
        )
    d.set_ylim(0, max(y) * 1.25)
    style(d, "Только чат · задержка p95, мс")
fig.text(
    0.054,
    0.029,
    "Короткие локальные прогоны. Задержка рассчитана по полученным репликам. Красным отмечены ступени, не прошедшие проверку.",
    fontsize=9,
    color=mute,
)
fig.savefig(folder / "load.png", dpi=155)
fig.savefig(folder / "load.svg")
plt.close(fig)

lines = [
    "# Сколько комнат выдержал Mac",
    "",
    f"**Полная консультация.** Наибольшее число пар, прошедших короткий тест с видео, трекингом, Whisper и обязательной очисткой текста, — **{capacity(full)}**. Для демонстрации используйте одну комнату.",
    "",
    f"**Другие режимы.** Звонок с трекингом без распознавания прошёл проверку на {capacity(groups['face'])} парах. В тесте только чата одновременно работали {capacity(chat)} пар. Это разные нагрузки.",
    "",
    "![Графики локальной нагрузки](load.png)",
    "",
    "| Режим | Пар | Время, с | CPU, % | RAM, ГиБ | Чат p95, мс | Видео¹ | Реплики² | Текст p95, с | Итог |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
]
for k in ["full", "face", "call", "chat"]:
    for r in groups[k]:

        def cell(key, r=r):
            return r[key].replace(".", ",") or "—"

        count = (r["rows"] + "/" + r["expected"]) if k == "full" else "—"
        values_list = [
            names[k],
            cell("rooms"),
            cell("seconds"),
            cell("cpu_pct"),
            cell("ram_gib"),
            cell("chat_p95_ms"),
            cell("fps_min"),
            count,
            cell("speech_p95_s") if k == "full" else "—",
            "Пройдено" if int(r["passed"]) else "Не пройдено",
        ]
        lines.append("| " + " | ".join(values_list) + " |")
lines.extend(
    [
        "",
        "¹ Минимальная среди браузеров средняя частота декодирования в кадрах/с. ² Число реплик по ролям у врача к концу окна наблюдения. При проверке учитывались обе стороны.",
        "",
        "## Как читать результаты",
        "",
    ]
)
if comparison:
    lines.extend(
        [
            "При трёх и четырёх комнатах транскрибация вышла за порог задержки, часть реплик не успела появиться. Проверка точности на синтезированных фразах описана [отдельно](speech.md).",
            "",
            f"Расшифровку выполняла {engine}. Для сравнения показан [первый замер с Whisper small](../load/report.md). Одновременно изменились нарезка звука, усиление и предварительная загрузка моделей. Сравнение отражает суммарный эффект этих изменений.",
            "",
            "Полные звонки измерялись в первой серии. Тесты чата, видео и трекинга без распознавания прошли после перезапуска сервера на том же Mac. Условия фоновой нагрузки могли отличаться.",
            "",
        ]
    )
elif before:
    n = 2
    old = next(r for r in before if int(r["rooms"]) == n)
    new = next(r for r in full if int(r["rooms"]) == n)
    lines.append(
        f"В двух комнатах p95 выдачи текста при последовательной обработке составил {old['speech_p95_s']} с. После разделения распознавания и очистки получили {new['speech_p95_s']} с. Сравнение основано на одном прогоне каждого варианта. [Исходные значения до оптимизации](baseline.csv)."
    )
    lines.append("")
lines.extend(
    [
        "Стенд — "
        + subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
        + f", {psutil.virtual_memory().total / 2**30:.0f} ГиБ, macOS "
        + platform.mac_ver()[0]
        + ", Python "
        + platform.python_version()
        + ". Все участники эмулируются на том же Mac. CPU отражает среднюю загрузку компьютера, RAM — максимум занятой памяти системы по оценке psutil. Интервал опроса 0,5 с.",
        "",
        "В каждой браузерной паре два изолированных окна Chromium передают видео 640×480 при 15 кадрах/с и звук по WebRTC. Чат отправляет 194-байтный текст примерно раз в секунду от врача. При трекинге настоящая модель MediaPipe обрабатывает тестовый портрет со смещением кадра. Контрольные сообщения чата и голоса не содержат данных пациентов.",
        "",
        "В полной серии обе роли почти одновременно произносят разные синтезированные фразы каждые 12 с. Для каждой роли предусмотрены три повтора. Через 30 с микрофоны отключаются, затем остаётся 10 с на доставку. p95 — 95-й процентиль по полученным строкам у обоих участников. Из времени получения строки вычитаются время начала фрагмента на сервере и длительность тестовой фразы. Это оценка задержки после окончания речи. Опоздавшие строки не входят в задержку, поэтому рядом показана полнота. "
        + engine
        + " распознаёт речь. Личные данные скрывает локальная Qwen3 4B.",
        "",
        "Критерии короткого теста — все сообщения чата доставлены с p95 до 500 мс, соединения сохранены, получены аудиопакеты и средняя частота видео каждого клиента не ниже 12 кадров/с. Для трекинга нужны показания на 90% опросов. Для расшифровки нужны все реплики обеих ролей, метка имени в репликах пациента, отсутствие ошибок и p95 не выше 10 с.",
        "",
        "В отдельном тесте чата каждая пара использовала два WebSocket-соединения без браузеров, аудио и видео. Отправлено по восемь сообщений на пару с чередованием направления. Время включает удержание активных пар без подготовки. Ограничение сервера по числу созданных комнат — 1000.",
        "",
        "**Границы вывода.** Это локальный экспресс-тест с синхронными пиками речи, по одному прогону на ступень. Он не подтверждает длительную устойчивость, пропускную способность Wi-Fi или предел на отдельных компьютерах. Точное число комнат для длительных консультаций требует повторов и длительного прогона.",
        "",
        "Данные — [таблица](results.csv), [отсчёты и времена](samples.jsonl) и [график SVG](load.svg). Из корня проекта графики можно собрать командой `LOAD_OUT="
        + os.path.relpath(folder, Path(__file__).resolve().parents[1])
        + " .venv/bin/python scripts/plot_load.py`. Новую серию запускает `bash run-load-test.sh` при остановленном сервере.",
    ]
)
(folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
