"""Verify exported records against source values and holdout rules."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import file_digest, sha256
import json
import math
from statistics import mean, pstdev

from build_corpus import CORPUS, SPLITS, time_split
from market_series import ROOT, read_series


def main():
    series = read_series()
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    ids, prompts, forecast_keys = set(), set(), set()
    periods = defaultdict(lambda: defaultdict(set))
    fin_groups = {}
    task_counts, source_counts, forecast_groups = Counter(), Counter(), Counter()
    for split in SPLITS:
        path = CORPUS / f"{split}.jsonl"
        with path.open("rb") as f:
            assert file_digest(f, "sha256").hexdigest() == manifest["splits"][split]["sha256"]
        counts = Counter()
        with path.open(encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                kind, m = row["task"], row["metadata"]
                q, a = row["messages"]
                assert row["split"] == split and q["role"] == "user" and a["role"] == "assistant"
                assert q["content"].strip() and a["content"].strip()
                prompt_key = sha256(" ".join(q["content"].casefold().split()).encode()).digest()
                assert row["id"] not in ids and prompt_key not in prompts
                ids.add(row["id"])
                prompts.add(prompt_key)
                counts[kind] += 1
                source_counts[m["label_type"]] += 1
                if "series_id" in m:
                    s = series[m["series_id"]]
                    if kind == "forecast":
                        origin, target = (date.fromisoformat(m[k]) for k in ("origin", "target_date"))
                        h = m["horizon"]
                        key = (s.key, origin, h)
                        assert key not in forecast_keys
                        forecast_keys.add(key)
                        forecast_groups[s.key] += 1
                        history = s.history(origin)
                        assert m["history"] == history and s.shift(origin, h) == target
                        assert s.shift(origin, -s.lag).isoformat() == history[-1][0]
                        assert m["target"] == s.values[target] == json.loads(a["content"])["price"]
                        dates = [date.fromisoformat(t) for t, _ in history] + [origin, target]
                    else:
                        first, end = (date.fromisoformat(m[k]) for k in ("period_start", "period_end"))
                        dates = [s.shift(first, i) for i in range(8 if kind == "numerical" else 6)]
                        assert dates[-1] == end
                        vals = [s.values[t] for t in dates]
                        if kind == "numerical":
                            formula = {
                                "absolute_change": lambda: vals[-1]-vals[0],
                                "mean": lambda: mean(vals),
                                "range": lambda: max(vals)-min(vals),
                                "standard_deviation": lambda: pstdev(vals),
                                "percent_change": lambda: 100*(vals[-1]/vals[0]-1),
                            }
                            assert math.isclose(formula[m["operation"]](), m["target"], abs_tol=1e-12)
                    assert all(time_split(t) == split for t in dates)
                    periods[s.key][split].update(dates)
                if group := m.get("report_group"):
                    assert fin_groups.setdefault(group, split) == split
        assert dict(counts) == manifest["splits"][split]["tasks"]
        task_counts.update(counts)
    for partitions in periods.values():
        a, b, c = (partitions[split] for split in SPLITS)
        assert not (a & b or a & c or b & c)
    assert len(ids) == manifest["total"] == 100000
    report = {
        "passed": True, "unique_rows": len(ids), "tasks": dict(task_counts),
        "label_types": dict(source_counts), "catalog_series": len(series),
        "series_used_for_forecasts": len(forecast_groups),
        "unique_forecast_series_origin_horizon": len(forecast_keys), "distinct_finqa_group_ids": len(fin_groups),
        "checks": ["JSON schema and unique prompts", "split file hashes", "all historical forecast target values",
                   "numeric formula recomputation", "all feature cutoff dates", "no historical period reused across splits",
                   "FinQA report groups disjoint across splits"],
    }
    (ROOT / "reports" / "corpus_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
