from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, Sequence

from openai import OpenAI


MARKDOWN_CONVERSION_PROMPT = """
Converta o texto abaixo para Markdown compativel com Obsidian.

Regras:
- Preserve o conteudo tecnico.
- Melhore a organizacao quando necessario.
- Use titulos, subtitulos, listas e blocos de codigo de forma adequada.
- Nao adicione informacoes que nao estejam no texto original.
- Se houver formulas LaTeX, use $$ para delimitar blocos matematicos.
- Para expressoes LaTeX inline, prefira $...$.
- Nao use delimitadores como \\( \\), \\[ \\] ou outros formatos.
- Retorne somente o conteudo Markdown final, sem comentarios adicionais.

Texto:

{{LAST_ASSISTANT_RESPONSE}}
""".strip()


SAVE_PATH_PROMPT = """
Voce deve escolher o melhor diretorio e o melhor nome de arquivo para salvar uma nota Markdown no Obsidian.

Considere a arvore atual do vault:

{{VAULT_TREE}}

Considere o conteudo da nota:

{{MARKDOWN_CONTENT}}

Regras:
- Escolha um diretorio existente quando possivel.
- Escolha um nome de arquivo claro, curto e descritivo.
- O nome deve terminar com .md.
- Evite caracteres invalidos para nomes de arquivos.
- Use kebab-case ou titulo legivel, mantendo consistencia.
- Retorne a resposta em JSON valido, sem Markdown e sem explicacoes.

Formato obrigatorio:

{
  "directory": "Computacao/Sistemas Operacionais",
  "filename": "paginacao-em-long-mode.md",
  "needs_new_directory": false,
  "suggested_new_directory": null
}
""".strip()


CONVERSATION_TITLE_PROMPT = """
Voce deve criar um titulo curto e claro para uma conversa.

Considere a primeira mensagem do usuario:

{{FIRST_USER_MESSAGE}}

Considere a primeira resposta do assistant:

{{FIRST_ASSISTANT_RESPONSE}}

Regras:
- O titulo deve resumir o tema principal da conversa.
- Use no maximo 6 palavras.
- Evite aspas, ponto final e comentarios extras.
- Retorne somente o titulo final.
""".strip()


@dataclass(slots=True)
class ChatMessage:
    role: Literal["developer", "user", "assistant"]
    content: str

    def as_api_input(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(slots=True)
class SaveLocationSuggestion:
    directory: str
    filename: str
    needs_new_directory: bool
    suggested_new_directory: str | None


class OpenAIChatClient:
    """Small wrapper around the OpenAI Responses API."""

    def __init__(self, api_key: str, model: str) -> None:
        self.model = model
        self._client = OpenAI(api_key=api_key)

    def generate_reply(self, messages: Sequence[ChatMessage]) -> str:
        response = self._client.responses.create(
            model=self.model,
            input=[message.as_api_input() for message in messages],
        )
        return self._extract_output_text(response)

    def convert_to_markdown(self, assistant_response: str) -> str:
        prompt = MARKDOWN_CONVERSION_PROMPT.replace(
            "{{LAST_ASSISTANT_RESPONSE}}",
            assistant_response.strip(),
        )
        response = self._client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "developer",
                    "content": "Return only the final Obsidian-compatible Markdown.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        return self._extract_output_text(response).strip()

    def suggest_save_location(
        self,
        vault_tree: str,
        markdown_content: str,
    ) -> SaveLocationSuggestion:
        prompt = (
            SAVE_PATH_PROMPT.replace("{{VAULT_TREE}}", vault_tree.strip())
            .replace("{{MARKDOWN_CONTENT}}", markdown_content.strip())
        )
        response = self._client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "developer",
                    "content": "Return only valid JSON for the requested schema.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        raw_text = self._extract_output_text(response).strip()
        return self._parse_save_location(raw_text)

    def generate_conversation_title(
        self,
        first_user_message: str,
        first_assistant_response: str,
    ) -> str:
        prompt = (
            CONVERSATION_TITLE_PROMPT.replace(
                "{{FIRST_USER_MESSAGE}}",
                first_user_message.strip(),
            ).replace(
                "{{FIRST_ASSISTANT_RESPONSE}}",
                first_assistant_response.strip(),
            )
        )
        response = self._client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "developer",
                    "content": "Return only the final conversation title.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        return self._extract_output_text(response).strip()

    @staticmethod
    def _extract_output_text(response: Any) -> str:
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()

        chunks: list[str] = []
        for item in getattr(response, "output", []) or []:
            if getattr(item, "type", None) != "message":
                continue
            for part in getattr(item, "content", []) or []:
                if getattr(part, "type", None) != "output_text":
                    continue
                text = getattr(part, "text", "")
                if text:
                    chunks.append(text)

        if chunks:
            return "\n".join(chunks).strip()

        raise RuntimeError("OpenAI response did not contain text output.")

    @classmethod
    def _parse_save_location(cls, raw_text: str) -> SaveLocationSuggestion:
        json_payload = cls._extract_json_object(raw_text)
        data = json.loads(json_payload)

        directory = str(data.get("directory", "") or "").strip().strip("/")
        filename = str(data.get("filename", "") or "").strip()
        needs_new_directory = bool(data.get("needs_new_directory", False))

        suggested = data.get("suggested_new_directory")
        suggested_new_directory = None
        if suggested is not None:
            suggested_new_directory = str(suggested).strip().strip("/") or None

        if not filename:
            raise RuntimeError("The model did not return a filename.")

        return SaveLocationSuggestion(
            directory=directory,
            filename=filename,
            needs_new_directory=needs_new_directory,
            suggested_new_directory=suggested_new_directory,
        )

    @staticmethod
    def _extract_json_object(raw_text: str) -> str:
        text = raw_text.strip()
        if text.startswith("```"):
            text = text.strip("`").strip()
            if text.lower().startswith("json"):
                text = text[4:].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end < start:
            raise RuntimeError(f"Could not parse JSON from model output: {raw_text}")
        return text[start : end + 1]
