"""把 AI 核实后的月度事件同步到两个静态页面。仅本地更新，浏览页面无需运行 Python。"""

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
LEVELS = ("重大", "重要", "关注")


def read_events(companies):
    """重读全部月份，按最新一期的北京时间划窗。跨月的日程沿用原事件 ID。"""
    events = {}
    files = sorted((ROOT / "data").glob("??????.json"))
    if not files:
        raise ValueError("缺少月度事件底稿")

    for path in files:
        issue = json.loads(path.read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(issue["asOf"])
        if stamp.utcoffset() != timedelta(hours=8) or path.stem != stamp.strftime("%Y%m"):
            raise ValueError(f"{path.name} 的截点须在当月，使用北京时间")
        seen = set()
        for item in issue["events"]:
            key = item["id"]
            if key in seen or not re.fullmatch(r"[a-z0-9-]+", key):
                raise ValueError(f"事件 ID 重复或无效：{key}")
            seen.add(key)
            if item["level"] not in LEVELS or not item["sources"]:
                raise ValueError(f"{key} 缺少级别或原文")
            if item["impact"].keys() - companies.keys() or (not item["impact"] and item["kind"] != "市场日程"):
                raise ValueError(f"{key} 请检查关联公司代码")
            for published, _, url in item["sources"]:
                if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
                    raise ValueError(f"{key} 缺少原文网址")
                if published and date.fromisoformat(published) > stamp.date():
                    raise ValueError(f"{key} 引用了截点之后的资料")
            news = date.fromisoformat(item["date"])
            if news.isoformat() != item["date"] or news > stamp.date():
                raise ValueError(f"{key} 未发生的日程请填写 on")
            if "on" in item and date.fromisoformat(item["on"]).isoformat() != item["on"]:
                raise ValueError(f"{key} 日程需使用 YYYY-MM-DD")
            # 后续月份补充同一事项，旧底稿不动，页面展示最新版本。
            events[key] = item

    return stamp, issue["coverage"], list(events.values()), files


def replace_block(page, name, content):
    start, end = f"<!-- {name}:start -->", f"<!-- {name}:end -->"
    if page.count(start) != 1 or page.count(end) != 1 or page.index(start) >= page.index(end):
        raise ValueError(f"请检查 {name} 页面标记")
    return page.split(start)[0] + start + "\n" + content + "\n    " + end + page.split(end)[1]


def highlights(rows, field):
    links = []
    period = "next" if field == "on" else "week"
    for item in rows:
        day = item[field]
        links.append(f'<a class="event-link" href="events/index.html?range={period}#{item["id"]}">'
                     f'<time datetime="{day}">{day[5:].replace("-", ".")}</time><span>{escape(item["title"])}</span></a>')
    return "\n          ".join(links) or "<p>本期暂无已核实的事项。</p>"


def make_week(stamp, recent, coming):
    """首页优先显示重大变化和最近的确定日程。两个窗口均可进入完整列表。"""
    today = stamp.date()
    start = today - timedelta(days=6)
    end = today + timedelta(days=7)
    major = [item for item in recent if item["level"] == "重大"]
    current = sum(item["last"] == today.isoformat() for item in recent)
    # 已在右栏展示的事项不重复占位，优先让不同类型的重大事项各露出一条。
    picks = [e for e in (major or recent) if e not in coming[:4]]
    first = {}
    for item in picks:
        first.setdefault(item["kind"], item)
    selected = list(first.values()) + [e for e in picks if first[e["kind"]] != e]
    featured = [e for e in picks if e in selected[:4]]
    return f'''    <section class="week" aria-labelledby="week-title">
      <div class="week-top">
        <h2 id="week-title">投资事件日历</h2>
        <p>截至 {stamp:%Y.%m.%d %H:%M}（北京）</p>
        <a href="events/index.html?range=today">当日动态 {current} 条</a>
        <a class="calendar-link" href="events/index.html">查看全部事件</a>
      </div>
      <div class="week-body" id="week-events">
        <div>
          <h3><a href="events/index.html?range=week">近七日 {len(recent)} 条</a><a href="events/index.html?range=week&amp;level=重大">重大 {len(major)} 条</a><small>{start:%m.%d} – {today:%m.%d}</small></h3>
          {highlights(featured or recent[:4], "last")}
        </div>
        <div>
          <h3><a href="events/index.html?range=next">未来七日提醒 {len(coming)} 条</a><small>{today + timedelta(days=1):%m.%d} – {end:%m.%d}</small></h3>
          {highlights(coming[:4], "on")}
        </div>
      </div>
      <button class="week-toggle" type="button" aria-controls="week-events" aria-expanded="false" hidden>展开更多事件</button>
    </section>'''


def entry(item, companies):
    """一项政策只生成一篇正文。按公司分别列出影响判断，保留原文及其各自日期。"""
    key = item["id"]
    level = item["level"]
    codes = " ".join(item["impact"])
    names = "、".join(companies[code] for code in item["impact"]) or "交易安排"
    effects = []
    for code, (direction, strength, reason) in item["impact"].items():
        effects.append(f'<li><a href="../index.html?q={code}#company-{code}">{escape(companies[code])}</a>'
                       f'<b>{escape(direction)}，影响程度{escape(strength)}</b>{escape(reason)}</li>')
    effect_list = "<ul>" + "".join(effects) + "</ul>" if effects else ""
    sources = []
    for published, label, url in item["sources"]:
        sources.append(f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
                       f'{escape(label)} {published or ""}</a>')

    days = item["date"]
    if "on" in item:
        days += " " + item["on"]
        timeline = f'<span>信息日期 {item["date"]}　日程 {item["on"]}</span>'
    else:
        timeline = ""
    return f'''      <article id="{key}" data-company="{codes}" data-sector="{escape(item["sector"])}" data-level="{level}" data-kind="{escape(item["kind"])}" data-day="{days}" data-display="{item["display"]}" data-range="{item["ranges"]}">
        <div class="when"><time datetime="{item["display"]}">{item["display"]}</time><span>{level}</span></div>
        <div class="story">
          <div class="labels"><b>{escape(item["kind"])}</b><span>{escape(item["status"])}</span>{timeline}</div>
          <h2>{escape(item["title"])}</h2>
          <p class="fact">{escape(item["fact"])}</p>
          <details>
            <summary>AI 解读与原文<span>{escape(names)}</span></summary>
            <div class="analysis">
              <h3>AI 影响分析　{escape(item["horizon"])}</h3>{effect_list}
              <p><strong>研究判断</strong>{escape(item["review"])}</p>
              <p><strong>后续观察</strong>{escape(item["watch"])}</p>
              <div class="sources">{' '.join(sources)}</div>
            </div>
          </details>
        </div>
      </article>'''


def make_filters(companies, items, recent, coming, day):
    choices = {
        "company": ("公司", [(code, f"{name} {code}") for code, name in companies.items()]),
        "sector": ("行业", [(s, s) for s in sorted({s for e in items for s in e["sector"].split("、")})]),
        "kind": ("类型", [(s, s) for s in sorted({e["kind"] for e in items})]),
        "level": ("级别", [(s, s) for s in LEVELS]),
    }
    fields = []
    for name, (label, options) in choices.items():
        values = "".join(f'<option value="{escape(v)}">{escape(t)}</option>' for v, t in options)
        fields.append(f'<select name="{name}" aria-label="{label}"><option value="">全部{label}</option>{values}</select>')
    current = sum(e["last"] == day for e in recent)
    return f'''      <div class="periods">
        <button type="button" data-period="" aria-pressed="true">全部 {len(items)}</button>
        <button type="button" data-period="today" aria-pressed="false">当日 {current}</button>
        <button type="button" data-period="week" aria-pressed="false">近七日 {len(recent)}</button>
        <button type="button" data-period="next" aria-pressed="false">未来七日 {len(coming)}</button>
      </div>
      <div class="fields">
        {" ".join(fields)}
        <input name="day" type="date" aria-label="信息或日程日期">
        <button type="reset">清除筛选</button>
      </div>'''


def main():
    home_path, calendar_path = ROOT.parent / "index.html", ROOT / "index.html"
    home = home_path.read_text(encoding="utf-8")
    calendar = calendar_path.read_text(encoding="utf-8")
    companies = dict(re.findall(r'<h2 id="company-([0-9]+\.[A-Z]+)">([^<]+)</h2>', home))
    folders = {p.name.rsplit("_", 1)[1] for p in ROOT.parent.glob("*_*.*") if p.is_dir()}
    if not companies or companies.keys() != folders:
        raise ValueError("请先核对首页公司与研究目录")
    stamp, coverage, items, files = read_events(companies)
    day = stamp.date().isoformat()
    start = (stamp.date() - timedelta(days=6)).isoformat()
    end = (stamp.date() + timedelta(days=7)).isoformat()

    # 同一事件可同时有本周进展和下周节点，主列表和公司计数都只记一次。
    for item in items:
        on = item.get("on", "")
        last = max(item["date"], on if on <= day else "")
        item["last"] = last
        item["ranges"] = " ".join(k for k, ok in (
            ("today", last == day), ("week", start <= last), ("next", day < on <= end)
        ) if ok)
        item["display"] = on if last < start and on > day else last

    recent = sorted((e for e in items if "week" in e["ranges"]), key=lambda e: e["last"], reverse=True)
    coming = sorted((e for e in items if "next" in e["ranges"]), key=lambda e: e["on"])
    counts = Counter(c for e in items for c in e["impact"])

    def company_link(match):
        code = match[2]
        n = counts[code]
        if not n:
            return match[1] + '<span class="event-count quiet">暂无事件</span></header>'
        return (match[1] + f'<a class="event-count" href="events/index.html?company={code}">'
                f'{n} 条相关事件</a></header>')

    home = replace_block(home, "week", make_week(stamp, recent, coming))
    # 每次按底稿重算，兼容首次生成及链接与空状态之间的切换。
    home, changes = re.subn(
        r'(<header class="company-heading"><h2 id="company-([^"]+)">[^\n]+?份报告</span>)'
        r'(?:<(?P<tag>a|span) class="event-count[^"]*"[^>]*>[^<]*</(?P=tag)>)?</header>',
        company_link, home)
    if changes != len(companies):
        raise ValueError("公司导航结构有变，请核对页面")

    links = " ".join(f'<a href="data/{p.name}">{p.stem[:4]} 年 {p.stem[4:]} 月底稿</a>' for p in reversed(files))
    meta = f'''      <p>北京时间 {stamp:%Y 年 %m 月 %d 日 %H:%M} 截止</p>
      <details class="notes"><summary>收录口径与底稿</summary>
        <p>{escape(coverage)}</p>
        <p>近七日含截点当天。未来七日从次日算起，同一事项可同时有本周进展和未来日程，全部列表只计一次。双市场公告按较早披露日列示，后续有实质进展则更新日期。市场日程不计入公司条数。</p>
        <p>重大、重要、关注为研究优先级。影响方向和程度是 AI 判断，原报告保留当时结论。</p>
        {links}
      </details>'''
    calendar = replace_block(calendar, "meta", meta)
    calendar = replace_block(calendar, "controls", make_filters(companies, items, recent, coming, day))
    # 当日进展置顶，接着列近七日、未在回顾中出现的未来日程、较早记录。
    ordered = recent + [e for e in coming if "week" not in e["ranges"]]
    ordered += sorted((e for e in items if not e["ranges"]), key=lambda e: e["last"], reverse=True)
    calendar = replace_block(calendar, "entries", "\n".join(entry(e, companies) for e in ordered))
    for path, body in [(calendar_path, calendar), (home_path, home)]:
        if path.read_text(encoding="utf-8") != body:
            path.write_text(body, encoding="utf-8")
    print(f"{day} 共 {len(items)} 条，近七日 {len(recent)} 条，未来七日 {len(coming)} 条，关联 {len(counts)} 家")


if __name__ == "__main__":
    main()
