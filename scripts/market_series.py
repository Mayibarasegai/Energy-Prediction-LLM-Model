"""Normalize public weekly and monthly releases without filling missing observations."""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
import json
import math
import re

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
WEEK = timedelta(days=7)


@dataclass
class Series:
    key: str
    name: str
    unit: str
    frequency: str
    family: str
    source: str
    values: dict

    @property
    def lag(self):
        return 2

    def shift(self, period, n):
        if self.frequency == "weekly":
            return period + n * WEEK
        year, month = divmod(period.year * 12 + period.month - 1 + n, 12)
        return date(year, month + 1, monthrange(year, month + 1)[1])

    def history(self, origin, length=12):
        periods = [self.shift(origin, n - self.lag) for n in range(1 - length, 1)]
        if all(t in self.values for t in periods):
            return [[t.isoformat(), self.values[t]] for t in periods]
        return None


def load_series(raw=RAW, names=None, daily=False):
    import xlrd
    import openpyxl

    sources = json.loads((raw / "sources.json").read_text(encoding="utf-8"))["files"]
    specs = [
        ("eia_petroleum_spot.xls", range(1, 8), "spot", None),
        ("eia_diesel_retail.xls", [1], "retail diesel", None),
        ("eia_gasoline_retail.xls", [3], "retail gasoline", ("NUS", "R10", "R20", "R30", "R40", "R50", "SCA")),
        ("eia_henry_hub.xls", [1], "spot gas", None),
        ("eia_distillate_stocks.xls", [1], "fundamentals", None),
        ("eia_distillate_exports.xls", [1], "fundamentals", None),
        ("eia_distillate_demand.xls", [1], "fundamentals", None),
        ("eia_refinery_utilization.xls", [1], "fundamentals", None),
    ]
    if daily:
        specs = [("eia_petroleum_daily.xls", range(1, 8), "spot", None),
                 ("eia_henry_hub_daily.xls", [1], "spot gas", None)]
    output = {}
    for name, worksheets, family, regions in specs:
        if names is not None and name not in names:
            continue
        book = xlrd.open_workbook(raw / name, on_demand=True)
        for number in worksheets:
            sheet = book.sheet_by_name(f"Data {number}")
            titles, keys = sheet.row_values(2), sheet.row_values(1)
            for column, key in enumerate(keys[1:], start=1):
                if regions and key.split("_")[-2] not in regions:
                    continue
                label, unit = re.fullmatch(r"\s*(.*?)\s*\(([^()]*)\)\s*", titles[column]).groups()
                values = {}
                for idx in range(3, sheet.nrows):
                    stamp, value = sheet.cell_value(idx, 0), sheet.cell_value(idx, column)
                    if not isinstance(value, (int, float)) or not math.isfinite(value):
                        continue
                    period = xlrd.xldate_as_datetime(stamp, book.datemode).date()
                    if family.startswith("retail"):
                        period -= timedelta(days=period.weekday())
                    if period in values:
                        raise ValueError(f"Duplicate period {period} for {key}")
                    values[period] = float(value)
                output[key] = Series(key, label, unit, "daily" if daily else "weekly", family, sources[name]["url"], values)
        book.release_resources()

    name = "world_bank_pink_sheet.xlsx"
    if daily or (names is not None and name not in names):
        return {key: series for key, series in output.items() if series.values}
    book = openpyxl.load_workbook(raw / name, read_only=True, data_only=True)
    rows = iter(book["Monthly Prices"].values)
    for _ in range(4):
        next(rows)
    labels, units = next(rows), next(rows)
    columns = {
        i: {} for i, label in enumerate(labels) if label and (
            1 <= i <= 10 or label.strip().lower() in {
                "copper", "aluminum", "gold", "silver", "iron ore, cfr spot", "wheat, us hrw", "maize",
            }
        )
    }
    for row in rows:
        if not re.fullmatch(r"\d{4}M\d{2}", str(row[0])):
            continue
        year, month = int(row[0][:4]), int(row[0][-2:])
        period = date(year, month, monthrange(year, month)[1])
        for column, values in columns.items():
            value = row[column]
            if isinstance(value, (int, float)) and math.isfinite(value):
                values[period] = float(value)
    for i, values in columns.items():
        key = "WB_" + re.sub(r"[^A-Z0-9]+", "_", labels[i].upper()).strip("_")
        output[key] = Series(key, labels[i].replace(" **", ""), units[i].strip("()"), "monthly",
                             "Pink Sheet energy" if i <= 10 else "Pink Sheet commodities",
                             sources[name]["url"], values)
    book.close()
    return {key: series for key, series in output.items() if series.values}


def export_series(series):
    import csv

    with (ROOT / "data" / "market_series.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("series_id", "period", "value"))
        for key, s in sorted(series.items()):
            writer.writerows((key, t.isoformat(), value) for t, value in sorted(s.values.items()))
    mapping = {}
    for key, s in sorted(series.items()):
        mapping[key] = {field: getattr(s, field) for field in ("name", "unit", "frequency", "family", "source")}
        mapping[key].update(first=min(s.values).isoformat(), last=max(s.values).isoformat(), n=len(s.values))
    (ROOT / "data" / "series_catalog.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8",
    )


def read_series():
    import csv

    data = ROOT / "data"
    mapping = json.loads((data / "series_catalog.json").read_text(encoding="utf-8"))
    series = {
        key: Series(key, meta["name"], meta["unit"], meta["frequency"], meta["family"], meta["source"], {})
        for key, meta in mapping.items()
    }
    with (data / "market_series.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            series[row["series_id"]].values[date.fromisoformat(row["period"])] = float(row["value"])
    return series
