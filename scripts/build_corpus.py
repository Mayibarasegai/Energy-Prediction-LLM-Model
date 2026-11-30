"""Build reproducible SFT JSONL with source provenance and chronological splits."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import file_digest, sha256
import json
import math
import random
import re
from statistics import mean, pstdev

from market_series import ROOT, RAW, load_series, export_series
from scenarios import generate

SEED = 20261126
SPLITS = ("train", "validation", "test")
END_TEST = date(2025, 12, 31)
CORPUS = ROOT / "data" / "corpus"
FINQA = "https://github.com/czyssrs/FinQA/tree/0f16e2867befa6840783e58be38c9efb9229d742/dataset"


def time_split(t):
    if t <= date(2018, 12, 31):
        return "train"
    if t <= date(2021, 12, 31):
        return "validation"
    return "test" if t <= END_TEST else None


def fmt(x):
    return f"{x:.6f}".rstrip("0").rstrip(".")


def record(kind, split, key, prompt, answer, **meta):
    identifier = sha256(key.encode("utf-8")).hexdigest()[:20]
    return {
        "id": f"{kind}-{identifier}", "split": split, "task": kind,
        "messages": [{"role": "user", "content": prompt}, {"role": "assistant", "content": answer}],
        "metadata": meta,
    }


def balanced(groups, limit, rng, quotas=(0.68, 0.14, 0.18)):
    """Round-robin over shuffled series; take only unique original groups/windows."""
    assert sum(quotas) == 1 or math.isclose(sum(quotas), 1)
    counts = [round(limit * quotas[0]), round(limit * quotas[1])]
    counts.append(limit - sum(counts))
    for split, count in zip(SPLITS, counts):
        queues = {k: list(v) for (p, k), v in groups.items() if p == split and v}
        for queue in queues.values():
            rng.shuffle(queue)
        if sum(map(len, queues.values())) < count:
            raise ValueError(f"{split} has only {sum(map(len, queues.values()))} windows for {count}")
        active = list(sorted(queues))
        for _ in range(count):
            key = active.pop(0)
            yield queues[key].pop()
            if queues[key]:
                active.append(key)


def forecast_candidates(series):
    groups = defaultdict(list)
    for key, s in series.items():
        if s.family == "fundamentals":
            continue
        horizons = (1, 2, 4, 8) if s.frequency == "weekly" else (1, 2, 3, 6)
        for origin in sorted(s.values):
            split = time_split(origin)
            if split is None:
                continue
            history = s.history(origin)
            if not history or time_split(date.fromisoformat(history[0][0])) != split:
                continue
            for h in horizons:
                target_date = s.shift(origin, h)
                if time_split(target_date) == split and target_date in s.values:
                    groups[split, key].append((split, s, origin, h, target_date, history))
    return groups


def forecast_rows(groups, rng):
    for split, s, origin, h, target_date, history in balanced(groups, 42000, rng):
        dates = "，".join(f"{t}: {fmt(v)}" for t, v in history)
        step = "周" if s.frequency == "weekly" else "月"
        prompt = (
            f"根据下列历史观测预测 {s.name}（{s.unit}）。预测时点 {origin}，"
            f"目标日期 {target_date}（{h}{step}后）。最近可用观测止于 {history[-1][0]}。"
            f"历史序列（日期：报价）：{dates}。请输出只有 price 字段的 JSON 数值。"
        )
        target = s.values[target_date]
        yield record(
            "forecast", split, f"{s.key}:{origin}:{h}", prompt, json.dumps({"price": target}),
            source=s.source, series_id=s.key, unit=s.unit, frequency=s.frequency,
            origin=str(origin), target_date=str(target_date), horizon=h, history=history,
            release_lag_periods=s.lag, label_type="historical_actual", target=target,
        )


def historical_candidates(series, length):
    groups = defaultdict(list)
    for key, s in series.items():
        for end in sorted(s.values):
            split = time_split(end)
            start = s.shift(end, 1-length)
            if split is None or time_split(start) != split:
                continue
            dates = [s.shift(start, i) for i in range(length)]
            if all(t in s.values for t in dates):
                groups[split, key].append((split, s, dates, [s.values[t] for t in dates]))
    return groups


def numerical_rows(series, rng):
    for split, s, periods, values in balanced(historical_candidates(series, 8), 23000, rng):
        start, end = values[0], values[-1]
        prompts = [
            ("absolute_change", "求期末减期初的绝对变化。", end-start, f"{fmt(end)}−{fmt(start)}"),
            ("mean", "求该窗口内观测的算术平均。", mean(values), "将 8 期观测相加再除以 8"),
            ("range", "求窗口内最高值与最低值之差。", max(values)-min(values), f"{fmt(max(values))}−{fmt(min(values))}"),
            ("standard_deviation", "求窗口内观测的总体标准差，分母取 8。", pstdev(values), "取各期对窗口均值的平方偏差均值，再开方"),
        ]
        if start > 0 and end >= 0 and s.family != "fundamentals":
            prompts.append(("percent_change", "求最后一期相对第一期的百分比变化。",
                            100*(end/start-1), f"({fmt(end)}/{fmt(start)}−1)×100%"))
        op, question, target, formula = rng.choice(prompts)
        data = ", ".join(f"{d}={fmt(v)}" for d, v in zip(periods, values))
        unit = "%" if op == "percent_change" else ("percentage points" if s.unit == "Percent" and op in {"absolute_change", "range"} else s.unit)
        yield record(
            "numerical", split, f"{s.key}:{periods[-1]}:{op}",
            f"{s.name}（{s.unit}）的历史记录：{data}。{question}",
            f"{formula}，结果为 {fmt(target)} {unit}。",
            source=s.source, series_id=s.key, operation=op, unit=unit, target=target,
            period_start=str(periods[0]), period_end=str(periods[-1]), label_type="computed_from_observations",
        )


def glossary_rows():
    from bs4 import BeautifulSoup

    files = json.loads((RAW / "sources.json").read_text(encoding="utf-8"))["files"]
    seen = set()
    for path in sorted(RAW.glob("eia_glossary_*.html")):
        soup = BeautifulSoup(path.read_bytes(), "html.parser")
        for tag in soup.select("p > strong"):
            anchor = tag.find("a", attrs={"name": True})
            if anchor is None:
                continue
            term = " ".join(tag.get_text(" ", strip=True).split()).rstrip(":")
            paragraph = " ".join(tag.parent.get_text(" ", strip=True).split())
            answer = paragraph[len(term):].lstrip(": ")
            norm = re.sub(r"\W+", "", term.casefold())
            if norm in seen or len(answer) < 22 or answer.casefold().startswith("see ") or len(answer) > 1450:
                continue
            seen.add(norm)
            k = int(sha256(norm.encode()).hexdigest()[:8], 16) % 100
            split = "train" if k < 80 else "validation" if k < 90 else "test"
            yield record("qa", split, "definition:"+norm, f"How does the EIA glossary define {term}?",
                         answer, source=files[path.name]["url"]+"#"+anchor["name"],
                         topic="energy_glossary", label_type="public_reference", language="en")


def history_qa(series, limit, rng):
    for split, s, dates, values in balanced(historical_candidates(series, 6), limit, rng):
        data = ", ".join(f"{d}={fmt(v)}" for d, v in zip(dates, values))
        values_and_dates = list(zip(values, dates))
        topic = rng.choice(("max_period", "min_period", "trend", "lookup"))
        if topic in {"max_period", "min_period"}:
            extreme = (max if topic == "max_period" else min)(values)
            selected = "、".join(str(d) for v, d in values_and_dates if v == extreme)
            what = "最高" if topic == "max_period" else "最低"
            question, answer = f"哪个日期录得{what}值？如并列请列出全部日期。", f"{selected}。{what}值为 {fmt(extreme)} {s.unit}。"
        elif topic == "trend":
            direction = "上涨" if values[-1] > values[0] else "下跌" if values[-1] < values[0] else "持平"
            question, answer = "与第一期相比，最后一期是上涨、下跌还是持平？引用两期观测。", (
                f"{direction}。{dates[0]} 为 {fmt(values[0])}，{dates[-1]} 为 {fmt(values[-1])}，单位为 {s.unit}。")
        else:
            i = rng.randrange(len(dates))
            question, answer = f"查询 {dates[i]} 的观测值并注明单位。", f"{fmt(values[i])} {s.unit}。"
        yield record(
            "qa", split, f"{s.key}:{dates[-1]}:{topic}",
            f"{s.name}（{s.unit}）在这段历史窗口的记录：{data}。{question}", answer,
            source=s.source, series_id=s.key, topic=topic, period_start=str(dates[0]),
            period_end=str(dates[-1]), label_type="computed_from_observations",
        )


def finqa_rows():
    # Group by issuer and report year across all input files, taking the most held-out
    # original split if a report occurs more than once.
    index = {"train": 0, "dev": 1, "test": 2}
    reports, seen = {}, set()
    for partition, priority in index.items():
        batch = json.loads((RAW / f"finqa_{partition}.json").read_bytes())
        for example in batch:
            group = example["filename"].rsplit("/", 1)[0]
            reports[group] = max(reports.get(group, 0), priority)
        del batch
    for partition in ("test", "dev", "train"):
        batch = json.loads((RAW / f"finqa_{partition}.json").read_bytes())
        for example in batch:
            qa = example["qa"]
            if not str(qa.get("question") or "").strip() or qa.get("answer") is None or not qa.get("gold_inds"):
                continue
            answer = str(qa["answer"]).strip()
            if not answer:
                continue
            group = example["filename"].rsplit("/", 1)[0]
            refs = "\n".join(str(value) for _, value in sorted(qa["gold_inds"].items()))
            prompt = f"Use the provided annual report excerpts to answer the question.\n\n{refs}\n\nQuestion: {qa['question']}"
            norm = " ".join(prompt.casefold().split())
            if norm in seen:
                continue
            seen.add(norm)
            yield record(
                "numerical", SPLITS[reports[group]], example["id"], prompt, answer,
                source=FINQA, source_id=example["id"], source_split=partition, report_group=group,
                label_type="human_annotated_financial_qa", context_type="gold_evidence", language="en",
                program=qa.get("program"), target=qa.get("exe_ans"),
            )
        del batch


def build():
    rng = random.Random(SEED)
    series = load_series()
    export_series(series)
    print(f"Loaded {len(series)} series and {sum(len(s.values) for s in series.values()):,} observations", flush=True)
    finqa = list(finqa_rows())
    glossary = list(glossary_rows())
    print(f"Usable FinQA: {len(finqa):,}, distinct glossary terms: {len(glossary):,}", flush=True)
    rows = [
        *forecast_rows(forecast_candidates(series), rng),
        *numerical_rows(series, rng),
        *finqa,
        *glossary,
        *history_qa(series, 20000-len(finqa)-len(glossary), rng),
    ]
    rows.extend(
        record("scenario", split, prompt, prompt, answer, topic=topic, target=target,
               label_type="synthetic_assumption", source="scripts/scenarios.py")
        for split, topic, prompt, answer, target in generate(SEED)
    )
    assert len(rows) == 100000, len(rows)
    # Avoid duplicate prompts and ensure deterministic random interleaving across tasks.
    assert len({row["id"] for row in rows}) == len(rows)
    assert len({row["messages"][0]["content"] for row in rows}) == len(rows)
    rng.shuffle(rows)
    CORPUS.mkdir(parents=True, exist_ok=True)
    counts = {}
    for split in SPLITS:
        batch = [r for r in rows if r["split"] == split]
        dest = CORPUS / f"{split}.jsonl"
        with dest.with_suffix(".tmp").open("w", encoding="utf-8", newline="\n") as handle:
            for row in batch:
                handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":"))+"\n")
        dest.with_suffix(".tmp").replace(dest)
        with dest.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        counts[split] = {"total": len(batch), "tasks": dict(Counter(r["task"] for r in batch)), "sha256": digest}
    summary = {"seed": SEED, "total": len(rows), "series": len(series), "splits": counts,
               "label_types": dict(Counter(r["metadata"]["label_type"] for r in rows))}
    (CORPUS / "manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    build()
