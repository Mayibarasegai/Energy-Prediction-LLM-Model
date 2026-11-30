"""Direct business-day forecasts and immutable paired evaluation records."""
from bisect import bisect_right
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from hashlib import blake2b
import json
from math import isfinite
import re
import sqlite3
import threading

import numpy as np

from market import ROOT, VAR, fmt
from market_series import load_series

DAILY_ROOT = ROOT / "data" / "daily"
DAILY_SOURCES = {
    "eia_petroleum_daily.xls": "https://www.eia.gov/dnav/pet/xls/PET_PRI_SPT_S1_D.xls",
    "eia_henry_hub_daily.xls": "https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls",
}
STAT_MODELS = ("ridge", "damped_trend")
ENQW = "enqw_daily"
MODELS = (*STAT_MODELS, ENQW)
HORIZONS = (1, 5, 10, 20)
VERSION = 1
WINDOW_DAYS = 5 * 366
ENQW_PROMPT_VERSION = 2


def read_daily():
    if not (DAILY_ROOT / "sources.json").is_file():
        return {}
    return load_series(DAILY_ROOT, DAILY_SOURCES, daily=True)


def business_dates(origin, count):
    # A date denotes a weekday. Official holiday closures have no realized value.
    return [d.astype(object) for d in np.busday_offset(
        np.datetime64(origin), np.arange(1, count + 1), roll="backward")]


def daily_forecasts(series, cutoff, targets):
    """Use exact-date training labels and compute a separate estimate for each target."""
    items = [(day, series.values[day]) for day in sorted(series.values)
             if cutoff - timedelta(days=WINDOW_DAYS + 60) <= day <= cutoff]
    if len(items) < 90:
        raise ValueError("当前日频样本不足，无法训练。")
    periods = np.array([day for day, _ in items], dtype="datetime64[D]")
    prices = np.array([p for _, p in items], dtype=float)
    indices = np.arange(20, len(prices))
    last = prices[indices]
    windows = np.lib.stride_tricks.sliding_window_view(prices, 21)
    vectors = np.column_stack([
        *(last - prices[indices - lag] for lag in (1, 2, 5, 10, 20)),
        last - windows[:, -5:].mean(axis=1), last - windows.mean(axis=1),
        np.diff(windows, axis=1).std(axis=1),
    ])
    weights = 0.8 ** np.arange(14, -1, -1)
    slope = float(np.average(np.diff(prices[-16:]), weights=weights))
    earnings = {model: [] for model in STAT_MODELS}
    for target in targets:
        step = int(np.busday_count(np.datetime64(cutoff), np.datetime64(target)))
        dates = np.busday_offset(periods[indices], step, roll="backward")
        labels = np.searchsorted(periods, dates)
        inside = labels < len(periods)
        matched = inside & (periods[np.minimum(labels, len(periods) - 1)] == dates)
        recent = periods[indices] >= np.datetime64(cutoff - timedelta(days=WINDOW_DAYS))
        valid = matched & recent
        if valid.sum() < 35:
            raise ValueError("当前日频样本不足，无法训练。")
        x = vectors[valid]
        y = prices[labels[valid]] - last[valid]
        center, scale = x.mean(axis=0), x.std(axis=0)
        scale[scale < 1e-9] = 1
        z = (x - center) / scale
        coef = np.linalg.solve(z.T @ z + 30 * np.eye(z.shape[1]), z.T @ (y - y.mean()))
        ridge = prices[-1] + y.mean() + ((vectors[-1] - center) / scale) @ coef
        trend = prices[-1] + slope * 0.82 * (1 - 0.82 ** step) / (1 - 0.82)
        earnings["ridge"].append(float(ridge))
        earnings["damped_trend"].append(float(trend))
    return earnings


def enqw_version(model):
    if not model.manifest:
        return None
    hashes = "".join(model.manifest[name] for name in ("gguf_sha256", "base_sha256"))
    return int.from_bytes(blake2b(f"{ENQW_PROMPT_VERSION}:{hashes}".encode(), digest_size=7).digest(), "big")


def predict_enqw(model, series, cutoff, origin, targets):
    """Forecast the specified daily targets in one constrained model response."""
    known = sorted(day for day in series.values if day <= cutoff)
    allow_negative = any(series.values[day] < 0 for day in known)
    observations = "，".join(f"{d}: {fmt(series.values[d])}" for d in known[-20:])
    wanted = "，".join(target["date"] for target in targets)
    length = len(targets)
    message = (
        f"根据以下日度历史观测预测 {series.name}（{series.unit}）。预测时点 {origin}，"
        f"最新可用日度观测截至 {cutoff}。历史日度报价（日期：报价）：{observations}。"
        f"目标日期按顺序为：{wanted}。逐日给出该日价格的点预测，必须按目标日期顺序返回 "
        f"{length} 个价格，保留合理的报价精度。只输出包含 prices 数组的 JSON。"
    )
    if allow_negative:
        item_schema = {"type": "number"}
    else:
        # A string pattern is enforced by llama.cpp's grammar even for decimals.
        pattern = r"^[0-9]+(\.[0-9]{1,4})?$"
        item_schema = {"type": "string", "pattern": pattern}
        message += '该序列使用非负的十进制报价。数组元素用十进制字符串表示，例如 "3.452"。'
    schema = {"type": "object", "required": ["prices"], "additionalProperties": False,
              "properties": {"prices": {"type": "array", "minItems": length, "maxItems": length,
                                        "items": item_schema}}}
    try:
        result = json.loads(model.chat([{"role": "user", "content": message}],
                                       max_tokens=30 + 14 * length, schema=schema))["prices"]
        if not isinstance(result, list) or len(result) != length:
            raise ValueError("invalid EnQW daily forecast length")
        if not allow_negative:
            if not all(isinstance(price, str) and re.fullmatch(pattern, price) for price in result):
                raise ValueError("invalid non-negative decimal quote")
            result = [float(price) for price in result]
        if not all(type(price) in (float, int) and isfinite(price) for price in result):
            raise ValueError("invalid EnQW daily forecast value")
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise RuntimeError("EnQW 未返回完整的日频预测。") from exc
    return [{**point, "price": price} for point, price in zip(targets, result)]


class DailyForecasts:
    def __init__(self, path=None):
        self.path = path or VAR / "daily-forecasts.sqlite3"
        self.enqw_lock = threading.Lock()
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS forecasts (
                    series TEXT NOT NULL, input_day TEXT NOT NULL, origin TEXT NOT NULL,
                    day TEXT NOT NULL, lead INTEGER NOT NULL, algorithm TEXT NOT NULL,
                    version INTEGER NOT NULL, price REAL NOT NULL, issued_utc TEXT NOT NULL,
                    PRIMARY KEY (series, input_day, day, algorithm, version)
                );
                CREATE TABLE IF NOT EXISTS actuals (
                    series TEXT NOT NULL, day TEXT NOT NULL, price REAL NOT NULL,
                    recorded_utc TEXT NOT NULL, PRIMARY KEY (series, day)
                );
                CREATE INDEX IF NOT EXISTS forecast_score ON forecasts(series, version, lead, day);
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def record(self, series, now=None):
        latest = max(series.values)
        now = now or datetime.now(timezone.utc)
        issue_day = now.date()
        stamp = now.isoformat()
        key = (series.key, str(latest), VERSION)
        with closing(self.connect()) as db, db:
            waiting = db.execute("""SELECT DISTINCT day FROM forecasts
                WHERE series = ? AND day <= ? AND day NOT IN (SELECT day FROM actuals WHERE series = ?)""",
                (series.key, str(latest), series.key))
            db.executemany("INSERT OR IGNORE INTO actuals VALUES (?, ?, ?, ?)",
                           [(series.key, row["day"], series.values[day], stamp)
                            for row in waiting if (day := date.fromisoformat(row["day"])) in series.values])
            exists = db.execute("SELECT 1 FROM forecasts WHERE series=? AND input_day=? AND version=? LIMIT 1", key).fetchone()
        if exists or latest > issue_day or (issue_day - latest).days > 21:
            return
        targets = business_dates(issue_day, HORIZONS[-1])
        estimates = daily_forecasts(series, latest, targets)
        # Both algorithm paths are committed together for a fair comparison.
        with closing(self.connect()) as db, db:
            db.executemany("INSERT OR IGNORE INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           [(series.key, str(latest), str(issue_day), str(target), lead,
                             algorithm, VERSION, price, stamp)
                            for algorithm, values in estimates.items()
                            for lead, (target, price) in enumerate(zip(targets, values), 1)])

    def performance(self, key, lead, version):
        # Compare forecasts made from the same release for exactly the same target and lead.
        query = """FROM forecasts AS r JOIN forecasts AS t USING (series, input_day, origin, day, lead)
            JOIN forecasts AS e USING (series, input_day, origin, day, lead)
            JOIN actuals AS a ON a.series=r.series AND a.day=r.day
            WHERE r.series=? AND r.lead=? AND r.version=? AND t.version=? AND e.version=?
            AND r.algorithm='ridge' AND t.algorithm='damped_trend' AND e.algorithm=?"""
        args = (key, lead, VERSION, VERSION, version, ENQW)
        with closing(self.connect()) as db:
            summary = db.execute("""SELECT COUNT(*) AS count, AVG(ABS(r.price-a.price)) AS ridge,
                AVG(ABS(t.price-a.price)) AS damped_trend, AVG(ABS(e.price-a.price)) AS enqw_daily """
                + query, args).fetchone()
            recent = db.execute("""SELECT r.origin, r.input_day, r.day, a.price AS actual,
                r.price AS ridge, t.price AS damped_trend, e.price AS enqw_daily """ + query
                + " ORDER BY r.day DESC, r.input_day DESC LIMIT 10", args).fetchall()
        return {"count":summary["count"], "mae":{algo:summary[algo] for algo in MODELS},
                "recent":[dict(row) for row in recent]}

    def enqw_rows(self, series, input_day, version):
        with closing(self.connect()) as db:
            return db.execute("""SELECT day, lead, price, issued_utc FROM forecasts
                WHERE series=? AND input_day=? AND algorithm=? AND version=? ORDER BY lead""",
                (series, input_day, ENQW, version)).fetchall()

    def archive_enqw(self, series, model):
        """Fill the EnQW path for the current release, without issuing past targets."""
        cutoff = max(series.values)
        version = enqw_version(model)
        if version is None:
            return
        with self.enqw_lock:
            self.record(series)
            known = {row["day"] for row in self.enqw_rows(series.key, str(cutoff), version)}
            today = datetime.now(timezone.utc).date().isoformat()
            with closing(self.connect()) as db:
                rows = db.execute("""SELECT day, lead, origin FROM forecasts WHERE series=? AND input_day=?
                    AND algorithm='ridge' AND version=? AND day>? ORDER BY lead""",
                    (series.key, str(cutoff), VERSION, today)).fetchall()
            missing = [{"date":r["day"], "horizon":r["lead"]} for r in rows if r["day"] not in known]
            if not missing:
                return
            origin = rows[0]["origin"]
            path = predict_enqw(model, series, cutoff, origin, missing)
            done = datetime.now(timezone.utc)
            with closing(self.connect()) as db, db:
                db.executemany("INSERT OR IGNORE INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               [(series.key, str(cutoff), origin, point["date"], point["horizon"],
                                 ENQW, version, point["price"], done.isoformat())
                                for point in path if point["date"] > done.date().isoformat()])

    def enqw_path(self, series, frame, args, model):
        if args.get("origin"):
            targets = [{"date":p["date"], "horizon":p["horizon"]} for p in frame["predictions"]["ridge"]]
            path = predict_enqw(model, series, date.fromisoformat(frame["latest_input"]), frame["origin"], targets)
            return path, datetime.now(timezone.utc).isoformat()
        horizon = frame["horizon"]
        if len(frame["predictions"].get(ENQW, [])) == horizon:
            return frame["predictions"][ENQW], frame["prediction_generated_at"][ENQW]
        self.archive_enqw(series, model)
        rows = [row for row in self.enqw_rows(series.key, frame["latest_input"], enqw_version(model))
                if row["lead"] <= horizon]
        if len(rows) != horizon:
            raise ValueError("当前日频预测尚未覆盖所选期限，请等待下一次日度报价。")
        return daily_points(rows), rows[-1]["issued_utc"]

    def market(self, series, args, version=None):
        horizon = int(args.get("horizon", 10))
        if horizon not in HORIZONS:
            raise ValueError("请选择支持的日频期限。")
        latest = max(series.values)
        days = sorted(series.values)
        stamps = {}
        if not args.get("origin"):
            self.record(series)
            with closing(self.connect()) as db:
                rows = db.execute("""SELECT day, origin, lead, algorithm, price, issued_utc
                    FROM forecasts WHERE series=? AND input_day=? AND version=? AND lead<=?
                    ORDER BY lead""", (series.key, str(latest), VERSION, horizon)).fetchall()
            if not rows:
                raise ValueError("日度报价过旧，等待更新后再发布预测。")
            origin, cutoff = date.fromisoformat(rows[0]["origin"]), latest
            paths = {algo: daily_points(r for r in rows if r["algorithm"] == algo)
                     for algo in STAT_MODELS}
            stamps = {row["algorithm"]:row["issued_utc"] for row in rows}
            enqw = [row for row in self.enqw_rows(series.key, str(cutoff), version) if row["lead"] <= horizon]
            if enqw:
                paths[ENQW] = daily_points(enqw)
                stamps[ENQW] = enqw[-1]["issued_utc"]
            issued = rows[0]["issued_utc"]
        else:
            origin = date.fromisoformat(args["origin"])
            if origin > datetime.now(timezone.utc).date():
                raise ValueError("预测时点须为今天或更早。")
            index = bisect_right(days, origin)
            if index < 90:
                raise ValueError("该日期前日频样本不足。")
            cutoff = days[index - 1]
            targets = business_dates(origin, horizon)
            paths = {algo: [{"date":str(d), "horizon":h, "price":p} for h, (d, p)
                            in enumerate(zip(targets, values), 1)]
                     for algo, values in daily_forecasts(series, cutoff, targets).items()}
            issued = None
        known = bisect_right(days, cutoff)
        first = cutoff - timedelta(days=3 * 366)
        window = days[bisect_right(days,first):known]
        basis = series.values[days[known - 5]]
        price = series.values[cutoff]
        target = paths[MODELS[0]][-1]["date"]
        return {"series":series.key, "name":series.name, "origin":str(origin), "latest_input":str(cutoff),
                "published":str(latest), "target_date":target, "horizon":horizon, "horizons":HORIZONS,
                "frequency":"daily", "unit_en":series.unit, "source":series.source, "price":price,
                "recent_change": (100 * (price - basis) / abs(basis)) if basis else None,
                "history":[{"date":str(d), "price":series.values[d]} for d in window],
                "realized":[{"date":str(d), "price":series.values[d]} for d in days[known:]
                            if origin < d <= date.fromisoformat(target)],
                "first_origin":str(days[89]), "predictions":paths, "generated_at":issued,
                "prediction_generated_at":stamps,
                "performance":self.performance(series.key, horizon, version)}


def daily_points(rows):
    return [{"date":r["day"], "horizon":r["lead"], "price":r["price"]} for r in rows]
