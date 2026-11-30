from openai import OpenAI

from ..ports import LLMGateway


class GatewayClient(LLMGateway):
    """Único ponto da aplicação que chama o AI Gateway (API compatível com OpenAI)."""

    def __init__(self, base_url: str, api_key: str, max_output_tokens: int):
        # Retries ficam no gateway: repetir também aqui multiplicaria as tentativas.
        self._client = OpenAI(base_url=f"{base_url}/v1", api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=self._max_output_tokens,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
