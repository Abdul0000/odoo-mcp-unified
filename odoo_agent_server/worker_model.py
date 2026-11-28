"""Provider-specific message exchange for the bounded coding worker."""

import json
from dataclasses import dataclass, field


@dataclass(frozen=True)
class WorkerModel:
    provider: str
    model: str | None
    key: str | None = field(repr=False)
    key_option: str
    model_option: str
    endpoint: str

    @property
    def missing(self):
        return [name for name, value in ((self.key_option, self.key), (self.model_option, self.model)) if not value]


class BudgetExceeded(Exception):
    pass


def exchange(client, config, record, instructions, tools, remaining):
    request = record["request"]
    if config.provider == "openai":
        body = {"model": config.model, "instructions": instructions,
                "input": record.get("next_input") or [{"role": "user", "content": request["task"]}],
                "tools": tools, "parallel_tool_calls": False,
                "max_output_tokens": min(remaining, request["max_output_tokens"]), "store": True}
        if record.get("previous_response_id"):
            body["previous_response_id"] = record["previous_response_id"]
        response = client.post(config.endpoint + "/responses", json=body,
                               headers={"Authorization": "Bearer " + config.key})
        response.raise_for_status()
        return response.json(), None
    messages = record.get("model_messages") or [{"role": "user", "content": request["task"]}]
    headers = {"x-api-key": config.key, "anthropic-version": "2023-06-01"}
    body = {
        "model": config.model,
        "system": [{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
        "tools": [{"name": tool["name"], "description": tool["description"], "input_schema": tool["parameters"]}
                  for tool in tools],
    }
    estimate = client.post(config.endpoint + "/messages/count_tokens", json=body, headers=headers)
    estimate.raise_for_status()
    output_budget = min(request["max_output_tokens"], remaining - int(estimate.json()["input_tokens"]))
    if output_budget < 256:
        raise BudgetExceeded
    response = client.post(config.endpoint + "/messages", headers=headers,
                           json={**body, "max_tokens": output_budget,
                                 "tool_choice": {"type": "auto", "disable_parallel_tool_use": True}})
    response.raise_for_status()
    result = response.json()
    blocks = result["content"]
    output = [{"type": "function_call", "call_id": b["id"], "name": b["name"], "arguments": json.dumps(b["input"])}
              for b in blocks if b["type"] == "tool_use"]
    output.append({"type": "message", "content": [{"type": "output_text", "text": b["text"]}
                                                  for b in blocks if b["type"] == "text"]})
    raw = result["usage"]
    cache_read = raw.get("cache_read_input_tokens", 0)
    cache_write = raw.get("cache_creation_input_tokens", 0)
    usage = {"input_tokens": raw["input_tokens"] + cache_read + cache_write,
             "output_tokens": raw["output_tokens"], "cache_read_tokens": cache_read,
             "cache_write_tokens": cache_write}
    usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
    completed = result["stop_reason"] == ("tool_use" if len(output) > 1 else "end_turn")
    return {"status": "completed" if completed else "incomplete", "usage": usage, "output": output}, [*messages, {
        "role": "assistant", "content": blocks,
    }]


def usage_totals(previous, usage, elapsed_ms):
    values = {
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "cache_read_tokens": usage.get("cache_read_tokens", (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)),
        "cache_write_tokens": usage.get("cache_write_tokens", 0),
        "model_latency_ms": elapsed_ms,
    }
    return {key: int((previous or {}).get(key, 0)) + int(value or 0) for key, value in values.items()}


def claude_followup(messages, outputs):
    return [*messages, {"role": "user", "content": [{
        "type": "tool_result", "tool_use_id": item["call_id"], "content": item["output"],
    } for item in outputs]}]
