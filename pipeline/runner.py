"""Ask every model in a run file every prompt, in every configuration, and save one row per answer.

Usage:
    python pipeline/runner.py config/runs/side_by_side.yaml
    python pipeline/runner.py config/runs/side_by_side.yaml --limit 2   # first 2 prompts only (smoke test)

A configuration is: model x mode (cold / skill) x thinking x web search x MCP (off / on).
Every row carries all of them, plus a one-line `config` label, so configurations never mix.
With `mcp: [false, true]` each prompt is asked with and without the Data Commons MCP tools,
and paired.csv puts the two answers side by side.

Outputs in results/<run_name>/:
    results.csv        one row per answer (scored later by scorer.py)
    paired.csv         without-MCP vs. with-MCP answers side by side (when both were run)
    mcp_log.jsonl      every MCP tool call: tool, arguments, full result, per answer
    errors.csv         calls that failed (only if any did)
    log.txt            retries and failures
    results_clean.csv  an easy-to-read copy
"""
import argparse
import asyncio
import contextlib
import csv
import json
import os
import sys
import time
from pathlib import Path

import litellm
import yaml

from clean_results import plain_text, write_clean
from mcp_test import daily_quota_hit as mcp_test_daily_quota_hit
from paired import config_label, report as write_paired_report

REPO_ROOT = Path(__file__).resolve().parent.parent
litellm.suppress_debug_info = True

RESULT_COLUMNS = [
    "id", "model", "mode", "thinking", "web_search", "repeat", "answer",
    "headline_number", "year_given", "source_claimed", "searched", "caveat",
    "number_score", "year_score", "source_score", "error_types",
    "input_tokens", "output_tokens", "cost", "seconds", "search_log", "error",
    # added after the shared columns, so older readers are unaffected
    "mcp", "config", "n_tool_calls", "search_cost",
]

# Data Commons answers this cheap request when it is up; the MCP server calls the same API.
DEFAULT_MCP_HEALTH_URL = "https://api.datacommons.org/v2/node?nodes=geoId/06"
HEALTH_WAITS = [0, 10, 30]  # seconds before each try: the server is sometimes slow to warm up


# ------------------------------------------------------------------ prompts and modes

def mode_cold(prompt, run):
    return [{"role": "user", "content": prompt}]


def mode_skill(prompt, run):
    skill = (REPO_ROOT / run["skill_file"]).read_text(encoding="utf-8")
    return [{"role": "system", "content": skill}, {"role": "user", "content": prompt}]


MODES = {"cold": mode_cold, "skill": mode_skill}


# ------------------------------------------------------------------ settings per model

def thinking_params(model, thinking):
    """litellm settings that turn thinking on or off for this model.

    A model entry can set its own with `thinking_params: {on: {...}, off: {...}}`; otherwise:
    Gemini and Groq have known switches; for other providers thinking on sends
    reasoning_effort=low and thinking off sends nothing (the provider default)."""
    if not model.get("supports_thinking"):
        return {}
    custom = model.get("thinking_params")
    if custom:
        return dict(custom.get("on" if thinking else "off") or {})
    if model["provider"] == "gemini":
        return {"reasoning_effort": "low" if thinking else "disable"}
    if model["provider"] == "groq":
        return {"reasoning_effort": "default" if thinking else "none"}
    return {"reasoning_effort": "low"} if thinking else {}


def web_search_params(model):
    if model["provider"] == "gemini":
        return {"tools": [{"googleSearch": {}}]}
    return {"web_search_options": {"search_context_size": "low"}}  # OpenAI / Anthropic via litellm


def token_cost(model, _response, input_tokens, output_tokens):
    """Config prices if given (price_input_per_m / price_output_per_m), else litellm's price table."""
    if "price_input_per_m" in model or "price_output_per_m" in model:
        return (input_tokens * model.get("price_input_per_m", 0)
                + output_tokens * model.get("price_output_per_m", 0)) / 1e6
    try:  # tokens only: web search fees are added separately from price_per_web_search
        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model["litellm_model"], prompt_tokens=input_tokens, completion_tokens=output_tokens)
        return prompt_cost + completion_cost
    except Exception:
        return 0.0


def has_price(model):
    if "price_input_per_m" in model or "price_output_per_m" in model:
        return True
    name = model["litellm_model"]
    return any(k in litellm.model_cost for k in (name, name.split("/", 1)[-1]))


# ------------------------------------------------------------------ one call without MCP

def build_search_log(response, grounding):
    queries, sources = [], []
    for g in grounding:
        if not isinstance(g, dict):
            continue
        queries.extend(g.get("webSearchQueries") or [])
        for chunk in g.get("groundingChunks") or []:
            web = chunk.get("web") or {}
            if web:
                sources.append({"title": web.get("title"), "uri": web.get("uri")})

    tool_calls = []
    for call in response.choices[0].message.tool_calls or []:
        fn = getattr(call, "function", None)
        tool_calls.append({"name": getattr(fn, "name", None),
                           "arguments": getattr(fn, "arguments", None)})

    details = getattr(response.usage, "prompt_tokens_details", None)
    billed_searches = getattr(details, "web_search_requests", None)

    if not (queries or sources or tool_calls):
        return "", queries, billed_searches
    log = json.dumps({"queries": queries, "sources": sources, "tool_calls": tool_calls,
                      "billed_search_requests": billed_searches}, ensure_ascii=False)
    return log, queries, billed_searches


TIMEOUT_SECONDS = 120
RETRYABLE = (litellm.Timeout, litellm.RateLimitError, litellm.ServiceUnavailableError,
             litellm.InternalServerError)


def ask(model, messages, thinking, web_search, log):
    kwargs = {"model": model["litellm_model"], "messages": messages,
              **model.get("params", {}), **thinking_params(model, thinking)}
    if web_search:
        kwargs.update(web_search_params(model))

    for wait in [30, 60, 120, None]:
        start = time.time()
        try:
            response = litellm.completion(**kwargs, timeout=TIMEOUT_SECONDS)
            break
        except RETRYABLE as err:
            error = f"{type(err).__name__}: {str(err).splitlines()[0][:200]}"
            if mcp_test_daily_quota_hit(str(err)) or ("check your plan and billing" in str(err) and web_search):
                reason = "daily quota used up" if mcp_test_daily_quota_hit(str(err)) else "web search needs a paid key"
                raise RuntimeError(f"Quota refused ({reason}): check the key's plan and billing") from err
            if wait is None:
                log(f"{error}, giving up")
                raise
            log(f"{error}, retrying in {wait}s")
            time.sleep(wait)
    seconds = round(time.time() - start, 2)

    input_tokens = response.usage.prompt_tokens or 0
    output_tokens = response.usage.completion_tokens or 0
    grounding = getattr(response, "vertex_ai_grounding_metadata", None) or []
    search_log, queries, billed = build_search_log(response, grounding)
    searched = bool(queries) or bool(billed)

    # Web search fees: billed per search on top of tokens. Count what the provider reports,
    # else one per answer that searched.
    n_searches = billed if billed else (1 if searched else 0)
    search_cost = n_searches * model.get("price_per_web_search", 0) if web_search else 0.0

    return {
        "answer": response.choices[0].message.content or "",
        "searched": searched,
        "search_log": search_log,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost": token_cost(model, response, input_tokens, output_tokens) + search_cost,
        "search_cost": search_cost,
        "seconds": seconds,
    }


# ------------------------------------------------------------------ MCP

def check_mcp_health(url):
    """Stop the run with a clear message unless the data server answers 200."""
    import requests
    headers = {"X-API-Key": os.environ["DC_API_KEY"]} if os.getenv("DC_API_KEY") else {}
    last = ""
    for wait in HEALTH_WAITS:
        if wait:
            print(f"  waiting {wait}s for the MCP data server to warm up...")
            time.sleep(wait)
        try:
            status = requests.get(url, headers=headers, timeout=15).status_code
        except requests.RequestException as err:
            status, last = None, f"{type(err).__name__}: {err}"
        if status == 200:
            print(f"MCP data server OK (200 from {url.split('?')[0]})")
            return
        if status in (401, 403):
            sys.exit(f"Stopped before asking any model: the MCP data server refused the key ({status}).\n"
                     "Check DC_API_KEY in .env (free key: https://apikeys.datacommons.org).")
        last = last if status is None else f"HTTP {status}"
    sys.exit(f"Stopped before asking any model: the MCP data server did not return 200 "
             f"after {len(HEALTH_WAITS)} tries ({last}).\nURL checked: {url.split('?')[0]}\n"
             "Wait a few minutes and rerun, or run without MCP (mcp: [false]).")


async def open_mcp(stack, run):
    import mcp_test
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    if not os.getenv("DC_API_KEY"):
        sys.exit("MCP runs need DC_API_KEY in .env (free key: https://apikeys.datacommons.org)")
    check_mcp_health(run.get("mcp_health_url", DEFAULT_MCP_HEALTH_URL))
    read, write = await stack.enter_async_context(stdio_client(mcp_test.server_params()))
    session = await stack.enter_async_context(ClientSession(read, write))
    await session.initialize()
    mcp_tools = (await session.list_tools()).tools
    if not mcp_tools:
        sys.exit("Stopped before asking any model: the MCP server started but offers no tools.")
    try:
        has_resources = bool((await session.list_resources()).resources)
    except Exception:
        has_resources = False
    print(f"MCP server up: {len(mcp_tools)} tools")
    return session, mcp_test.to_openai_tools(mcp_tools, with_bridge=has_resources)


async def ask_mcp(model, messages, thinking, session, tools):
    import mcp_test
    system = next((m["content"] for m in messages if m["role"] == "system"), None)
    prompt = next(m["content"] for m in messages if m["role"] == "user")
    extra = {**model.get("params", {}), **thinking_params(model, thinking)}
    r = await mcp_test.ask(model["litellm_model"], prompt, session=session, tools=tools, nudge=True,
                           system=system, extra=extra,
                           result_chars=model.get("mcp_result_chars", mcp_test.TOOL_RESULT_CHARS),
                           force_final_answer=True)
    # Tokens are summed over every turn of the tool loop, so tool results sent back to the
    # model (the main extra cost of MCP) are included.
    cost = token_cost(model, None, r["input_tokens"], r["output_tokens"])
    preview = [{k: c[k] for k in ("tool", "args", "result_preview", "is_error")} for c in r["calls"]]
    return {
        "answer": r["answer"],
        "searched": bool(r["calls"]),
        "search_log": json.dumps({"tool_calls": preview}, ensure_ascii=False) if r["calls"] else "",
        "n_tool_calls": len(r["calls"]),
        "input_tokens": r["input_tokens"],
        "output_tokens": r["output_tokens"],
        "cost": cost,
        "search_cost": 0.0,
        "seconds": round(r["seconds"], 2),
        "error": r["error"] + (" | One MCP request is bigger than this key's per-minute token limit: "
                               "set a lower mcp_result_chars for this model in the config"
                               if "too large" in r["error"].lower() else ""),
        "_calls": r["calls"],
        "_forced": r.get("forced_final_answer", False),
    }


# ------------------------------------------------------------------ the run

def load_env():
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def as_list(value, default):
    if value is None:
        return default
    return value if isinstance(value, list) else [value]


def build_grid(run, prompts):
    """Every (prompt, model, mode, thinking, web, mcp, repeat) the run asks for and the model supports.

    Older run files that list `mcp` as a mode still work: it means cold + MCP on."""
    modes = list(run["modes"])
    mcp_values = [bool(v) for v in as_list(run.get("mcp"), [False])]
    combos = [(m, mc) for m in modes if m != "mcp" for mc in mcp_values]
    if "mcp" in modes and ("cold", True) not in combos:
        combos.append(("cold", True))
    unknown = {m for m, _ in combos} - set(MODES)
    if unknown:
        sys.exit(f"unknown modes {sorted(unknown)}; choose from {sorted(MODES)} "
                 "(turn MCP on with `mcp: [false, true]`)")

    return [
        (p, name, model, mode, thinking, web, mcp, repeat)
        for repeat in range(1, run["repeats"] + 1)
        for p in prompts
        for name, model in run["models"].items()
        for mode, mcp in combos
        for thinking in run["thinking"]
        for web in run["web_search"]
        if (model.get("supports_thinking") or not thinking)
        and (model.get("supports_web_search") or not web)
        and not (mcp and web)  # MCP tools and built-in web search don't mix in one request
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_file")
    ap.add_argument("--limit", type=int, default=0, help="only the first N prompts (for a quick test)")
    args = ap.parse_args()
    asyncio.run(run_file(args.run_file, limit=args.limit))


def load_prompts(run, limit=0):
    prompts = []
    for path in run["prompts"]:
        with open(REPO_ROOT / path, newline="", encoding="utf-8-sig") as f:
            prompts.extend(csv.DictReader(f))
    return prompts[:limit] if limit else prompts


async def run_file(run_path, limit=0):
    load_env()
    with open(run_path) as f:
        run = yaml.safe_load(f)

    unpriced = [n for n, m in run["models"].items() if not has_price(m)]
    if unpriced:
        sys.exit(f"No price for {unpriced}: litellm doesn't know these models, so the budget cap "
                 "can't work. Add price_input_per_m and price_output_per_m to their config entries.")

    grid = build_grid(run, load_prompts(run, limit))
    out_dir = REPO_ROOT / "results" / run["run_name"]
    out_dir.mkdir(parents=True, exist_ok=True)
    async with contextlib.AsyncExitStack() as stack:
        session = tools = None
        if any(g[6] for g in grid):
            session, tools = await open_mcp(stack, run)
        await run_grid(run, grid, out_dir, session, tools)


async def run_grid(run, grid, out_dir, session, tools):
    done = errors = skipped = 0
    out_of_quota = set()  # models whose key used up its daily allowance
    errors_path = out_dir / "errors.csv"
    mcp_log_path = out_dir / "mcp_log.jsonl"
    total_cap = run["budget_usd"]
    spent, spent_by_model = 0.0, {}
    with open(out_dir / "results.csv", "w", newline="", encoding="utf-8") as f, \
         open(errors_path, "w", newline="", encoding="utf-8") as ef, \
         open(mcp_log_path, "w", encoding="utf-8") as mcp_log, \
         open(out_dir / "log.txt", "w", encoding="utf-8") as log_file:
        writer = csv.DictWriter(f, fieldnames=RESULT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        error_writer = csv.DictWriter(ef, fieldnames=RESULT_COLUMNS, lineterminator="\n")
        error_writer.writeheader()
        for n, (p, name, model, mode, thinking, web, mcp, repeat) in enumerate(grid, 1):
            if spent >= total_cap:
                break
            model_cap = model.get("budget_usd")
            if (model_cap is not None and spent_by_model.get(name, 0) >= model_cap) or name in out_of_quota:
                skipped += 1
                continue
            row = {c: "" for c in RESULT_COLUMNS}
            row.update({"id": p["id"], "model": name, "mode": mode, "thinking": thinking,
                        "web_search": web, "repeat": repeat, "mcp": mcp})
            row["config"] = config_label(row, mcp)
            label = f"[{n}/{len(grid)}] {p['id']} {row['config']} repeat={repeat}"
            print(label)

            def log(message):
                line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {label} {message}"
                print(line)
                log_file.write(line + "\n")
                log_file.flush()

            messages = MODES[mode](p["prompt"], run)
            try:
                if mcp:
                    result = await ask_mcp(model, messages, thinking, session, tools)
                else:
                    result = ask(model, messages, thinking, web, log)
            except Exception as err:
                first_line = str(err).splitlines()[0][:300] if str(err) else ""
                message = f"{type(err).__name__}: {first_line}"
                if mcp and "too large" in str(err).lower():
                    message += (" | One MCP request is bigger than this key's per-minute token limit: "
                                "set a lower mcp_result_chars for this model in the config")
                log(f"failed: {message}")
                result = {"error": message, "cost": 0}
            calls = result.pop("_calls", None)
            forced = result.pop("_forced", False)
            if result.get("answer"):
                result["answer"] = plain_text(result["answer"])
            spent += result["cost"]
            spent_by_model[name] = spent_by_model.get(name, 0) + result["cost"]
            done += 1
            row.update(result)
            if not mcp:
                row["n_tool_calls"] = 0
            if mcp:
                mcp_log.write(json.dumps({
                    "id": p["id"], "model": name, "litellm_model": model["litellm_model"], "mode": mode,
                    "thinking": thinking, "web_search": web, "repeat": repeat, "config": row["config"],
                    "calls": calls or [], "forced_final_answer": forced, "answer": result.get("answer", ""), "error": result.get("error", ""),
                    "input_tokens": result.get("input_tokens"), "output_tokens": result.get("output_tokens"),
                    "cost": result.get("cost"),
                }, ensure_ascii=False, default=str) + "\n")
                mcp_log.flush()
            if row["error"] and not row["answer"]:
                if mcp_test_daily_quota_hit(row["error"]):
                    out_of_quota.add(name)
                    log(f"{name}: daily quota used up; skipping its remaining calls")
                errors += 1
                error_writer.writerow(row)
                ef.flush()
            else:
                writer.writerow(row)
                f.flush()
    if not errors:
        errors_path.unlink()
    if not any(g[6] for g in grid):
        mcp_log_path.unlink()
    if spent >= total_cap and done < len(grid):
        print(f"Stopped at the ${total_cap:.2f} budget cap after {done} of {len(grid)} calls")
    if skipped:
        capped = [n for n, m in run["models"].items()
                  if m.get("budget_usd") is not None and spent_by_model.get(n, 0) >= m["budget_usd"]]
        reasons = ([f"budget cap reached for {', '.join(capped)}"] if capped else []) + \
                  ([f"daily quota used up for {', '.join(sorted(out_of_quota))} (rerun tomorrow)"]
                   if out_of_quota else [])
        print(f"Skipped {skipped} calls: {'; '.join(reasons)}")
    print(f"Done: {done - errors} answers saved, {errors} calls failed"
          + (f" (in {errors_path.relative_to(REPO_ROOT)})" if errors else "") + f", ${spent:.4f} spent")
    for name, s in spent_by_model.items():
        print(f"  {name}: ${s:.4f}")
    clean_path = write_clean(out_dir / "results.csv")
    print(f"Easy-to-read copy: {clean_path.relative_to(REPO_ROOT)}")
    write_paired_report(out_dir / "results.csv")


if __name__ == "__main__":
    main()
