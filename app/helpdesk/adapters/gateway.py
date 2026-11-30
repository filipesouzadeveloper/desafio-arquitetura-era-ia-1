import openai
from openai import OpenAI

from ..ports import GatewayUnavailable, LLMGateway


class GatewayClient(LLMGateway):
    """Único ponto da aplicação que chama o AI Gateway (API compatível com OpenAI)."""

    def __init__(self, base_url: str, api_key: str, max_output_tokens: int):
        # Retries e fallback ficam no gateway: repetir também aqui multiplicaria as tentativas.
        self._client = OpenAI(base_url=f"{base_url}/v1", api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, task: str, content: str, timeout: float) -> str:
        try:
            response = self._client.chat.completions.create(
                model=capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
                timeout=timeout,
            )
        except openai.APITimeoutError as exc:
            raise GatewayUnavailable(f"A capacidade {capability} não respondeu em {timeout:g} s") from exc
        except openai.APIStatusError as exc:
            raise GatewayUnavailable(f"A capacidade {capability} está indisponível (gateway respondeu {exc.status_code})") from exc
        except openai.APIConnectionError as exc:
            raise GatewayUnavailable("Não foi possível conectar ao AI Gateway") from exc
        return response.choices[0].message.content
