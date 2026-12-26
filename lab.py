"""Run a shopping recommendation evaluation with a fixed catalog."""

import argparse
from collections import Counter
from contextlib import nullcontext
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def report_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def client():
    if not os.environ.get("LANGFUSE_PUBLIC_KEY"):
        return None
    from langfuse import get_client
    return get_client()


def observation(tracer, name, data, kind="span", **kwargs):
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_observation(name=name, as_type=kind, input=data, **kwargs)


def call(prompt, payload, events, tracer, model):
    content = (ROOT / "prompts" / (prompt + ".txt")).read_text(encoding="utf-8")
    messages = [{"role": "system", "content": content},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    body = {"model": model, "messages": messages, "stream": False}
    event = {"stage": prompt, "input": payload}
    events.append(event)
    start = time.perf_counter()
    try:
        with observation(tracer, prompt, messages, "generation", model=model) as span:
            url = os.environ["MODEL_BASE_URL"].rstrip("/") + "/chat/completions"
            req = Request(url, json.dumps(body, ensure_ascii=False).encode("utf-8"),
                          {"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["MODEL_API_KEY"]})
            with urlopen(req, timeout=120) as response:
                result = json.load(response)
            raw = result["choices"][0]["message"]["content"]
            event.update(raw=raw, usage=result.get("usage"))
            if span is not None:
                usage = result.get("usage") or {}
                counts = {new: usage[old] for new, old in
                          (("input", "prompt_tokens"), ("output", "completion_tokens"), ("total", "total_tokens"))
                          if isinstance(usage.get(old), int)}
                span.update(output=raw, usage_details=counts)
        value = raw.strip()
        if value.startswith("```") and value.endswith("```"):
            value = value.split("\n", 1)[1][:-3]
        output = json.loads(value)
        if not isinstance(output, dict):
            raise ValueError("模型必须返回 JSON 对象")
        return output
    finally:
        event["elapsed_seconds"] = round(time.perf_counter() - start, 4)


def preference_score(product, case):
    return sum(product["facts"].get(k) == v for k, v in case["preferred"].items())


def demo(case, catalog, version):
    """Authored teaching outputs. These fixtures simulate both outcomes."""
    eligible = sorted((catalog[sku] for sku in case["gold"]),
                      key=lambda product: -preference_score(product, case))
    picks = eligible[:3]
    items = [{"sku": product["sku"], "claims": {
        key: product["facts"][key] for key in ("model", "color", *case["required"], *case["preferred"])
    }} for product in picks]
    if version == "one_pass" and case["id"] in {"R02", "R04", "R11", "R12", "R15"}:
        wrong = next(product for product in catalog.values()
                     if product["sku"] not in case["gold"] and any(
                         product["facts"].get(k) != v for k, v in items[0]["claims"].items()))
        items[0]["sku"] = wrong["sku"]
    return items, [p["sku"] for p in picks] if version == "two_pass" else list(catalog)


def pipeline(case, catalog, version, events, tracer, model):
    task = {key: value for key, value in case.items() if key != "gold"}
    cards = list(catalog.values())
    if version == "one_pass":
        output = call("one_pass", {"task": task, "candidates": cards}, events, tracer, model)
        return output.get("items"), list(catalog)
    summaries = [{key: product[key] for key in ("sku", "title", "summary")} for product in cards]
    result = call("shortlist", {"task": task, "candidates": summaries}, events, tracer, model)
    ids = result.get("skus")
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 12 or
            any(not isinstance(sku, str) or sku not in catalog for sku in ids) or len(ids) != len(set(ids))):
        raise ValueError("初筛 SKU 为空、重复、未知或超出上限")
    with observation(tracer, "catalog.lookup_by_sku", ids) as span:
        selected = [catalog[sku] for sku in ids]
        if span is not None:
            span.update(output=selected)
    output = call("two_pass_rank", {"task": task, "candidates": selected}, events, tracer, model)
    return output.get("items"), ids


def evaluate(case, items, candidate_ids, catalog):
    if not isinstance(items, list) or any(
            not isinstance(item, dict) or not isinstance(item.get("sku"), str) or
            not isinstance(item.get("claims"), dict) for item in items):
        raise ValueError("排序输出不符合 items/sku/claims 结构")
    ids = [item["sku"] for item in items]
    selected = [catalog[sku] for sku in ids if sku in catalog]
    bad_claims = []
    cross_candidates = []
    for item in items:
        sku, claims = item["sku"], item["claims"]
        facts = catalog.get(sku, {}).get("facts", {})
        mismatched = [k for k, value in claims.items() if k not in facts or facts[k] != value or value is None]
        if mismatched:
            bad_claims.append({"sku": sku, "fields": mismatched})
            other = [key for key, product in catalog.items() if key != sku and all(
                product["facts"].get(k) == v and v is not None for k, v in claims.items())]
            if other and sku in catalog:
                cross_candidates.append({"sku": sku, "possible_sources": other})
    def status(value):
        return "pass" if value else "fail"
    preference = [preference_score(product, case) for product in selected]
    eligible_selection = all(sku in case["gold"] for sku in ids)
    core = {
        "C1": status(len(selected) == len(ids) and all(p["facts"]["model"] == case["model"] for p in selected)),
        "C2": status(eligible_selection),
        "C3": status(preference == sorted(preference, reverse=True)) if case["preferred"] and len(selected) > 1 else "unresolved",
        "C4": status(not bad_claims and all(len(item["claims"]) >= 2 and
                    set(item["claims"]).issubset({"model", "color", "title", *case["required"], *case["preferred"]}) for item in items)),
        "C5": status(len(ids) <= 3 and len(ids) == len(set(ids)) and all(sku in candidate_ids for sku in ids)),
    }
    if not ids:
        core.update(C1="unresolved", C2="fail" if case["gold"] else "unresolved", C4="unresolved")
    return {"core": core, "invalid_claim_records": bad_claims, "cross_sku_candidates": cross_candidates,
            "shortlist_gold_retained": len(set(candidate_ids).intersection(case["gold"])), "gold_count": len(case["gold"])}


def run(args):
    cases = read("data/cases.json")
    if args.case:
        cases = [case for case in cases if case["id"] == args.case]
        if not cases:
            raise SystemExit("题号不存在")
    catalog = {p["sku"]: p for p in read("data/products.json")}
    live = args.mode == "live"
    if (live or args.judge) and not all(os.environ.get(k) for k in ("MODEL_BASE_URL", "MODEL_API_KEY", "MODEL_NAME")):
        raise SystemExit("请设置 MODEL_BASE_URL、MODEL_API_KEY、MODEL_NAME")
    tracer = client()
    rubric = read("data/rubric.json")
    output = ROOT / "results" / args.mode
    output.mkdir(parents=True, exist_ok=True)
    results = []
    try:
        for version in ("one_pass", "two_pass"):
            for case in cases:
                run_row = {"case": case["id"], "version": version, "status": "failed", "agent_calls": [], "judge_calls": []}
                results.append(run_row)
                with observation(tracer, version + "." + case["id"], case["message"]) as span:
                    try:
                        if live:
                            items, shortlist = pipeline(case, catalog, version, run_row["agent_calls"], tracer, os.environ["MODEL_NAME"])
                        else:
                            items, shortlist = demo(case, catalog, version)
                        run_row.update(items=items, shortlist=shortlist,
                                       evaluation=evaluate(case, items, shortlist, catalog), status="ok")
                    except Exception as error:
                        run_row["error"] = type(error).__name__ + ": " + str(error)
                    if args.judge and run_row["status"] == "ok":
                        product_pairs = [{"output": item, "product": catalog.get(item["sku"])} for item in items]
                        judge_input = {"task": {k: v for k, v in case.items() if k != "gold"},
                                       "products": product_pairs, "rubric": rubric, "available_skus": shortlist}
                        try:
                            verdict = call("judge", judge_input, run_row["judge_calls"], tracer,
                                           os.environ.get("JUDGE_MODEL") or os.environ["MODEL_NAME"])
                            if set(verdict) != set(rubric) or any(
                                    not isinstance(v, dict) or v.get("status") not in {"pass", "fail", "unresolved"}
                                    or not isinstance(v.get("reason"), str) for v in verdict.values()):
                                raise ValueError("Judge 未返回五项合法判定")
                            run_row["judge"] = verdict
                        except Exception as error:
                            run_row["judge_error"] = type(error).__name__ + ": " + str(error)
                    if span is not None:
                        span.update(output=run_row)
                report_json(output / "runs.json", results)
    finally:
        if tracer is not None:
            tracer.flush()
    summarize(results, output, args.mode)


def summarize(rows, output, mode):
    summary = {}
    for version in ("one_pass", "two_pass"):
        trials = [row for row in rows if row["version"] == version]
        ok = [row for row in trials if row["status"] == "ok"]
        counts = Counter(value for row in ok for value in row["evaluation"]["core"].values())
        shared = Counter(value["status"] for row in ok for value in row.get("judge", {}).values())
        calls = [stage for row in trials for stage in row["agent_calls"]]
        total = [(stage.get("usage") or {}).get("total_tokens") for stage in calls]
        item_count = sum(len(row["items"]) for row in ok)
        pass_denominator = counts["pass"] + counts["fail"]
        summary[version] = {
            "completed": len(ok), "attempted": len(trials), "recommendations": item_count,
            "wrong_sku_fact_records": sum(len(row["evaluation"]["invalid_claim_records"]) for row in ok),
            "candidate_cross_sku_records": sum(len(row["evaluation"]["cross_sku_candidates"]) for row in ok),
            "core": dict(counts), "core_pass_rate": counts["pass"] / pass_denominator if pass_denominator else None,
            "judge_core": dict(shared), "judge_completed": sum("judge" in row for row in ok),
            "gold_retained": sum(row["evaluation"]["shortlist_gold_retained"] for row in ok),
            "gold_total": sum(row["evaluation"]["gold_count"] for row in ok),
            "tokens_with_reported_usage": sum(value for value in total if isinstance(value, int)) if any(
                isinstance(value, int) for value in total) else None,
            "calls_with_usage": sum(isinstance(value, int) for value in total), "agent_calls": len(calls),
            "agent_model_seconds": round(sum(stage["elapsed_seconds"] for stage in calls), 3) if calls else None,
        }
    result = {"mode": mode, "versions": summary}
    report_json(output / "comparison.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not any(row["status"] == "ok" for row in rows):
        raise SystemExit("运行失败，具体原因见 runs.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("replay", "live"))
    parser.add_argument("--case", help="例如 R15。省略则运行全部 15 题")
    parser.add_argument("--judge", action="store_true", help="额外调用模型评审五项 Core")
    run(parser.parse_args())
