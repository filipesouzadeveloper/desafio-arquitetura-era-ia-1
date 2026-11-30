from collections.abc import Iterator
from contextlib import contextmanager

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
        with self._translate_errors(capability, timeout):
            response = self._create(capability, task, content, timeout, stream=False)
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str, timeout: float) -> Iterator[str]:
        # No streaming, `timeout` limita a espera por cada trecho (inclusive o primeiro).
        with self._translate_errors(capability, timeout):
            for chunk in self._create(capability, task, content, timeout, stream=True):
                text = chunk.choices[0].delta.content if chunk.choices else None
                if text:
                    yield text

    def _create(self, capability: str, task: str, content: str, timeout: float, stream: bool):
        return self._client.chat.completions.create(
            model=capability,
            max_tokens=self._max_output_tokens,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            timeout=timeout,
            stream=stream,
        )

    @staticmethod
    @contextmanager
    def _translate_errors(capability: str, timeout: float):
        try:
            yield
        except openai.APITimeoutError as exc:
            raise GatewayUnavailable(f"A capacidade {capability} não respondeu em {timeout:g} s") from exc
        except openai.APIStatusError as exc:
            raise GatewayUnavailable(
                f"A capacidade {capability} está indisponível (gateway respondeu {exc.status_code})") from exc
        except openai.APIConnectionError as exc:
            raise GatewayUnavailable("Não foi possível conectar ao AI Gateway") from exc
        except openai.APIError as exc:  # erro enviado pelo gateway no meio do stream
            raise GatewayUnavailable(f"A capacidade {capability} interrompeu a geração") from exc
