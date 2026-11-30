"""Local numeric forecasts and a chronological holdout report."""
import argparse
from collections import defaultdict
from datetime import date
import json
import math
from statistics import mean
from urllib.request import Request, urlopen

from market_series import ROOT, read_series

CORPUS = ROOT / "data" / "corpus"
REPORTS = ROOT / "reports"
CORE = "EER_EPD2DXL0_PF4_Y35NY_DPG"
MODELS = ("persistence", "moving_average_4", "ridge")


def features(history, origin):
    prices = [item[1] for item in history]
    latest = prices[-1]
    phase = 2 * math.pi * ((origin.timetuple().tm_yday - 1) / 365.25)
    x = [latest, *(prices[-i] - latest for i in (2, 3, 5, 9, 12)),
         max(prices) - min(prices), math.sin(phase), math.cos(phase)]
    return latest, x


def fit(history_groups):
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    training = defaultdict(list)
    for m in history_groups["train"]:
        key, h, origin = m["series_id"], m["horizon"], date.fromisoformat(m["origin"])
        base, vector = features(m["history"], origin)
        training[key, h].append((vector, m["target"]-base))
    models = {}
    for key, rows in training.items():
        if len(rows) >= 24:
            x, y = zip(*rows)
            models[key] = make_pipeline(StandardScaler(), Ridge(alpha=10)).fit(x, y)
    return models


def fit_for_operation(s, horizon, origin):
    """Retrain on all labels already observable at the requested forecast origin."""
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    last_known = s.shift(origin, -s.lag)
    x, y = [], []
    for t in sorted(s.values):
        target_date = s.shift(t, horizon)
        if target_date > last_known:
            break
        history = s.history(t)
        if history and target_date in s.values:
            base, vector = features(history, t)
            x.append(vector)
            y.append(s.values[target_date]-base)
    if len(y) < 24:
        return None
    return make_pipeline(StandardScaler(), Ridge(alpha=10)).fit(x, y)


def predictions(origin, history, model):
    latest, vector = features(history, origin)
    values = {"persistence": latest, "moving_average_4": mean(v for _, v in history[-4:])}
    if model is not None:
        values["ridge"] = latest + float(model.predict([vector])[0])
    return values


def read_forecast_samples():
    groups = defaultdict(list)
    for split in ("train", "validation", "test"):
        with (CORPUS / f"{split}.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["task"] == "forecast":
                    groups[split].append(row["metadata"])
    return groups


def backtest(series):
    groups = read_forecast_samples()
    trained = fit(groups)
    rows = {}
    evaluations = {
        "validation": groups["validation"],
        "test": groups["test"],
        "test_2025": [row for row in groups["test"] if row["target_date"][:4] == "2025"],
    }
    for split, examples in evaluations.items():
        errors = defaultdict(lambda: {m: [] for m in MODELS})
        for row in examples:
            key, h = row["series_id"], row["horizon"]
            origin = date.fromisoformat(row["origin"])
            model = trained.get((key, h))
            if model is None:
                continue
            for name, estimate in predictions(origin, row["history"], model).items():
                errors[key, h][name].append(estimate-row["target"])
        details = []
        for (key, h), models in sorted(errors.items()):
            metrics = {
                name: {"mae": mean(abs(e) for e in values), "rmse": math.sqrt(mean(e*e for e in values))}
                for name, values in models.items()
            }
            details.append({"series_id": key, "horizon": h, "unit": series[key].unit,
                            "n": len(models["persistence"]), "metrics": metrics})
        relative = {m: [] for m in MODELS}
        for item in details:
            base = item["metrics"]["persistence"]["mae"]
            if base > 0:
                for m in MODELS:
                    relative[m].append(item["metrics"][m]["mae"]/base)
        rows[split] = {
            "examples": len(examples), "scored": sum(d["n"] for d in details),
            "macro_relative_mae": {m: mean(v) for m, v in relative.items()},
            "details": details,
        }
    report = {"fitting": "train only, fixed Ridge alpha=10, direct horizon, no updating on validation/test",
              "relative_mae": "mean of model MAE / persistence MAE over series-horizon pairs with nonzero baseline MAE",
              "splits": rows}
    (REPORTS / "forecast_backtest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {key: {k: v for k, v in value.items() if k != "details"} for key, value in rows.items()}


def operational_forecast(series, key, origin, horizon):
    s = series[key]
    last_complete_origin = max(s.values)
    origin = origin or last_complete_origin
    if s.shift(origin, 0) != origin or origin not in s.values:
        raise ValueError("Choose a date on the series observation calendar (see data/market_series.csv).")
    history = s.history(origin)
    if not history:
        raise ValueError("The 12-observation history is incomplete for this origin.")
    ridge = fit_for_operation(s, horizon, origin)
    estimates = predictions(origin, history, ridge)
    selected, validation = baseline_selection(key, horizon, estimates)
    return {"series_id": key, "name": s.name, "source": s.source, "as_of": str(origin),
            "latest_input": history[-1][0], "target_date": str(s.shift(origin, horizon)),
            "horizon": horizon, "frequency": s.frequency, "unit": s.unit,
            "selected_method": selected, "validation": validation,
            "price": estimates[selected], "all_baselines": estimates}


def baseline_selection(key, horizon, estimates):
    report = REPORTS / "forecast_backtest.json"
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
        for row in data["splits"]["validation"]["details"]:
            if row["series_id"] == key and row["horizon"] == horizon and row["n"] >= 12:
                method = min(estimates, key=lambda name: row["metrics"][name]["mae"])
                return method, {"n": row["n"], "mae": row["metrics"][method]["mae"]}
    return "persistence", None


def explain(result, port):
    message = {
        "model": "energy-local",
        "messages": [
            {"role": "system", "content": "用中文解释系统给出的预测数值、目标日期、单位和方法。只引用输入字段，保持所有数值和日期，并用两句话说明本地基线反映的信号。"},
            {"role": "user", "content": json.dumps(result, ensure_ascii=False)},
        ],
        "temperature": 0, "max_tokens": 180,
    }
    request = Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                      data=json.dumps(message).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=120) as response:
        return json.load(response)["choices"][0]["message"]["content"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("backtest")
    live = sub.add_parser("predict")
    live.add_argument("--series", default=CORE)
    live.add_argument("--horizon", type=int, default=4)
    live.add_argument("--as-of", type=date.fromisoformat)
    live.add_argument("--explain", action="store_true")
    live.add_argument("--port", type=int, default=8066)
    args = parser.parse_args()
    series = read_series()
    if args.command == "backtest":
        result = backtest(series)
    else:
        if args.horizon <= 0:
            parser.error("--horizon must be positive")
        if args.series not in series:
            parser.error("Unknown series. See data/series_catalog.json.")
        result = operational_forecast(series, args.series, args.as_of, args.horizon)
        if args.explain:
            result["model_explanation"] = explain(result, args.port)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
