"""Reproduce corpus forecast prompts and build dated market histories."""
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import math
import sys
import threading

from prepare_adapter import ROOT, VAR

sys.path.insert(0, str(ROOT / "scripts"))
from build_corpus import fmt
from forecast import CORE
from market_series import read_series

FEATURED = {
    CORE: ("纽约港柴油", "ULSD", "成品油"),
    "RWTC": ("WTI 原油", "WTI", "原油"),
    "RBRTE": ("布伦特原油", "BRENT", "原油"),
    "RNGWHHD": ("Henry Hub 天然气", "HH", "天然气"),
    "EMD_EPD2D_PTE_NUS_DPG": ("美国柴油零售", "US DIESEL", "成品油"),
    "WB_COAL_AUSTRALIAN": ("澳大利亚动力煤", "COAL", "煤炭"),
    "WB_COPPER": ("国际铜价", "COPPER", "金属"),
}
UNITS = {
    "Dollars per Gallon": "美元/加仑", "Dollars per Barrel": "美元/桶",
    "Dollars per Million Btu": "美元/MMBtu", "$/bbl": "美元/桶", "$/mt": "美元/吨",
    "$/mmbtu": "美元/MMBtu", "$/troy oz": "美元/金衡盎司", "$/kg": "美元/公斤",
}


class Markets:
    def __init__(self, data=None, previous=None, revision=0, daily=None):
        data = read_series() if data is None else data
        self.revision = revision
        self.daily = daily or {}
        self.series = {key: value for key, value in data.items() if value.family != "fundamentals"}
        self.periods = {key: sorted(s.values) for key, s in self.series.items()}
        self.valid = {key: [d for d in self.periods[key] if s.history(d)] for key, s in self.series.items()}
        self.features = {key: values for key, values in FEATURED.items() if key in self.series}
        self.cache_file = VAR / "forecast-cache.json"
        self.market = lru_cache(maxsize=160)(self._market)
        self.lock = previous.lock if previous else threading.Lock()
        if previous:
            self.forecast_cache = previous.forecast_cache
        else:
            try:
                self.forecast_cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.forecast_cache = {}

    def catalog(self):
        markets = []
        for key in (*self.features, *(key for key in self.series if key not in self.features)):
            s = self.series[key]
            if not self.valid[key]:
                continue
            label, ticker, sector = self.features.get(key, (s.name, key, s.family))
            latest = self.valid[key][-1]
            prev, published = self.periods[key][-2:]
            a, b = s.values[prev], s.values[published]
            markets.append({"id": key, "label": label, "symbol": ticker, "sector": sector,
                            "source_name": "World Bank" if key.startswith("WB_") else "EIA",
                            "name": s.name, "frequency": s.frequency, "unit": UNITS.get(s.unit, s.unit), "unit_en": s.unit,
                            "latest": str(latest), "published": str(published), "first": str(self.valid[key][0]),
                            "price": b, "change": percent_change(b, a), "featured": key in self.features,
                            "daily": key in self.daily,
                            "daily_latest":str(max(self.daily[key].values)) if key in self.daily else None})
        return markets

    def select(self, args):
        key = args.get("series", CORE)
        if key not in self.series or not self.valid[key]:
            raise ValueError("请选择有可用历史数据的品种。")
        s = self.series[key]
        available = self.valid[key]
        requested = date.fromisoformat(args["origin"]) if args.get("origin") else available[-1]
        index = bisect_right(available, requested)
        if index == 0:
            raise ValueError("该日期前没有连续 12 期观测。")
        origin = available[index - 1]
        horizons = (1, 2, 4, 8) if s.frequency == "weekly" else (1, 2, 3, 6)
        horizon = int(args.get("horizon", horizons[2]))
        if horizon not in horizons:
            raise ValueError("请选择当前频率支持的预测期限。")
        return s, origin, horizons, horizon

    def _market(self, key, origin, horizon):
        s = self.series[key]
        prepared = s.history(origin)
        last = date.fromisoformat(prepared[-1][0])
        start = max(last - timedelta(days=3 * 366), self.periods[key][0])
        last_target = s.shift(origin, horizon)
        measures, realized = [], []
        distance = 0
        while (day := s.shift(last, distance)) >= start:
            measures.append({"date": str(day), "price": s.values.get(day)})
            distance -= 1
        for step in range(1, horizon + 1):
            day = s.shift(origin, step)
            if day in s.values:
                realized.append({"date": str(day), "price": s.values[day]})
        supported = (1, 2, 4, 8) if s.frequency == "weekly" else (1, 2, 3, 6)
        current = prepared[-1][1]
        return {
            "series": key, "name": s.name, "origin": str(origin), "latest_input": str(last),
            "horizon": horizon, "horizons": list(supported), "target_date": str(last_target),
            "frequency": s.frequency, "unit": UNITS.get(s.unit, s.unit), "unit_en": s.unit, "source": s.source,
            "price": current, "recent_change": percent_change(current, prepared[-5][1]),
            "history": list(reversed(measures)), "realized": realized,
            "published": str(self.periods[key][-1]), "lag": s.lag,
            "data_revision": self.revision,
        }

    def predict(self, s, origin, horizons, horizon, model):
        if model.status()["state"] != "ready":
            raise RuntimeError(model.status()["detail"] or "模型正在加载，请稍候。")
        model_id = model.manifest["gguf_sha256"] + model.manifest["base_sha256"]
        history = s.history(origin)
        frequency = "周" if s.frequency == "weekly" else "月"
        serialized = "，".join(f"{stamp}: {fmt(price)}" for stamp, price in history)
        path = []
        for step in (h for h in horizons if h <= horizon):
            target = s.shift(origin, step)
            prompt = (
                f"根据下列历史观测预测 {s.name}（{s.unit}）。预测时点 {origin}，"
                f"目标日期 {target}（{step}{frequency}后）。最近可用观测止于 {history[-1][0]}。"
                f"历史序列（日期：报价）：{serialized}。请输出只有 price 字段的 JSON 数值。"
            )
            cache_key = json.dumps((model_id, prompt), ensure_ascii=False)
            with self.lock:
                record = self.forecast_cache.get(cache_key)
                if not isinstance(record, dict):
                    reply = model.chat([{"role": "user", "content": prompt}], max_tokens=56, price=True)
                    number = json.loads(reply)["price"]
                    if type(number) not in {int, float} or not math.isfinite(number):
                        raise RuntimeError("模型未给出有效数值。")
                    record = {"price": number, "generated_at": datetime.now(timezone.utc).isoformat()}
                    self.forecast_cache[cache_key] = record
                    if len(self.forecast_cache) > 300:
                        del self.forecast_cache[next(iter(self.forecast_cache))]
                    temp = self.cache_file.with_suffix(".tmp")
                    temp.write_text(json.dumps(self.forecast_cache, ensure_ascii=False), encoding="utf-8")
                    temp.replace(self.cache_file)
            path.append({"date": str(target), "horizon": step, **record})
        return {"path": path, "generated_at": path[-1]["generated_at"], "data_revision": self.revision,
                "model_step": model.manifest["step"], "origin": str(origin)}


def percent_change(value, start):
    return (value - start) / abs(start) * 100 if start != 0 else None
