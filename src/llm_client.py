from __future__ import annotations

from openai import OpenAI

from src import config


def get_client() -> OpenAI:
    if not config.SILICONFLOW_API_KEY:
        raise RuntimeError("请在 .env 中设置 SILICONFLOW_API_KEY")
    return OpenAI(
        api_key=config.SILICONFLOW_API_KEY,
        base_url=config.SILICONFLOW_BASE_URL,
    )


def chat_once(system: str, user: str, temperature: float = 0.1) -> str:
    client = get_client()
    resp = client.chat.completions.create(
        model=config.SILICONFLOW_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=temperature,
    )
    choice = resp.choices[0]
    if not choice.message or not choice.message.content:
        return ""
    return choice.message.content.strip()
