"""Run Pydantic AI in a private per-task process, using the same campus tools as Codex."""
import asyncio
import functools
import json
import sys
import uuid
from urllib.parse import urlsplit

import httpx
from openai import AsyncOpenAI
from pydantic_ai import Agent, ModelRetry, UsageLimits
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.deepseek import DeepSeekProvider

import solis_tools
from solis_runtime import TOOL_LABELS, delivery_gaps, offline_request, step
from solis_store import database


def emit(event):
    print(json.dumps(event, ensure_ascii=True), flush=True)


def traced_tool(name):
    func = getattr(solis_tools, name)

    @functools.wraps(func)
    def wrapped(*args, **kwargs):
        item = uuid.uuid4().hex
        with database(True) as db:
            solis_tools.active(db)
            step(db, solis_tools.RUN, item, "tool", TOOL_LABELS[name], "active")
        try:
            result = func(*args, **kwargs)
        except (ValueError, KeyError) as exc:
            with database(True) as db:
                step(db, solis_tools.RUN, item, "tool", TOOL_LABELS[name], "failed")
            raise ModelRetry(str(exc)[:400]) from exc
        with database(True) as db:
            step(db, solis_tools.RUN, item, "tool", TOOL_LABELS[name], "done")
        return result
    return wrapped


async def execute(spec):
    tools = [traced_tool(name) for name in TOOL_LABELS
             if name != "find_hackathons" or not offline_request(spec["question"])]
    budgets = {"快速回复":8, "标准模式":16, "深度思考":25}
    async with httpx.AsyncClient(follow_redirects=False, timeout=90) as http:
        client = AsyncOpenAI(api_key=spec["key"] or "local", base_url=spec["endpoint"],
                             http_client=http, max_retries=1)
        profile = (DeepSeekProvider.model_profile(spec["model"])
                   if urlsplit(spec["endpoint"]).hostname == "api.deepseek.com" else None)
        model = OpenAIChatModel(spec["model"], provider=OpenAIProvider(openai_client=client), profile=profile)
        agent = Agent(model, instructions=spec["instructions"], tools=tools, retries=2)

        @agent.output_validator
        def verify_output(text: str) -> str:
            gaps = delivery_gaps(solis_tools.RUN, spec["question"])
            if gaps:
                raise ModelRetry("交付检查发现尚缺：" + "、".join(gaps) + "。请完成对应操作再返回。")
            return text

        with database(True) as db:
            step(db, solis_tools.RUN, "turn", "connection", "已启动 Pydantic AI · "+spec["model"], "done")
        result = await agent.run(spec["prompt"], usage_limits=UsageLimits(
            request_limit=budgets[spec["mode"]], tool_calls_limit=40))
        return result.output


if __name__ == "__main__":
    solis_tools.RUN = sys.argv[1]
    try:
        reply = asyncio.run(execute(json.load(sys.stdin)))
        emit({"type":"item.completed","item":{"id":"answer","type":"agent_message","text":reply}})
        emit({"type":"turn.completed"})
    except Exception as exc:
        # Never emit provider response bodies, SDK request objects or credentials.
        cause = exc
        status = None
        while cause:
            status = getattr(cause, "status_code", None)
            if status:
                break
            cause = cause.__cause__
        emit({"type":"turn.failed","error":{"message":str(status or type(exc).__name__)}})
        sys.exit(1)

